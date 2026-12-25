#!/usr/bin/env python3
"""
Phase 3 – Generate the synthetic sales-force layer on top of real CMS data.

EVERYTHING WRITTEN BY THIS SCRIPT IS SYNTHETIC (seeded, reproducible), except
that monthly Rx values are allocations of real CMS annual totals and reconcile
to them exactly. Rules and parameters: scripts/config.py and
docs/assumptions.md §3.

Steps
  1. Alignment   ZIP5 -> territory (120) -> district (12) -> region (4), balanced
                 on ALIGNMENT_BASIS_YEAR market TRx.
  2. Roster      reps, managers, hire dates, salaries, vacancies, assignments.
  3. Monthly Rx  annual CMS TRx -> months (seasonality + product trend + noise),
                 integer TRx; fills and cost allocated exactly in tenths/cents.
  4. Quotas      2024 quarterly territory quotas (history/potential blend),
                 with deliberately mis-set quotas (answer key kept separately).
  5. Calls       2024 rep x prescriber x month calls from a tiered call plan.
  6. Dim_Date, Dim_Territory, Sec_UserAccess.

Outputs: data/synthetic/  (see docs/data_dictionary.md)
Usage:   python scripts/03_generate_synthetic.py
"""
from __future__ import annotations

import hashlib
import json
import logging
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from faker import Faker

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cfg  # noqa: E402

log = logging.getLogger("synthetic")
OUT = cfg.DATA_SYNTHETIC
PLAN_START, PLAN_END = date(cfg.PLAN_YEAR, 1, 1), date(cfg.PLAN_YEAR, 12, 31)

# Independent random streams per component: changing one step never shifts another.
_streams = np.random.SeedSequence(cfg.RANDOM_SEED).spawn(6)
RNG = {k: np.random.default_rng(s) for k, s in
       zip(["roster", "monthly", "quota", "calls", "effort", "vacancy"], _streams)}


# =========================================================================== #
# Helpers
# =========================================================================== #
def largest_remainder(totals: np.ndarray, shares: np.ndarray) -> np.ndarray:
    """Split integer totals (n,) across columns by shares (n,k); rows sum exactly to totals."""
    raw = totals[:, None] * shares
    base = np.floor(raw).astype(np.int64)
    rem = (totals - base.sum(axis=1)).astype(np.int64)
    order = np.argsort(-(raw - base), axis=1, kind="stable")
    ranks = np.empty_like(order)
    np.put_along_axis(ranks, order, np.arange(shares.shape[1])[None, :].repeat(len(totals), 0), axis=1)
    return base + (ranks < rem[:, None])


def month_starts(year: int) -> list[date]:
    return [date(year, m, 1) for m in range(1, 13)]


def days_in_month(d: date) -> int:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return (nxt - d).days


def overlap_days(a0: date, a1: date, b0: date, b1: date) -> int:
    return max(0, (min(a1, b1) - max(a0, b0)).days + 1)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# =========================================================================== #
# 1. Alignment
# =========================================================================== #
def geography_units() -> pd.DataFrame:
    rows, order = [], 0
    for rid, r in cfg.REGIONS.items():
        for did, (dname, units) in r["districts"].items():
            for u in units:
                state, lo, hi = (u, 0, 999) if isinstance(u, str) else u
                rows.append(dict(region_id=rid, region_name=r["name"], district_id=did,
                                 district_name=dname, unit_order=order, state=state, zip3_min=lo, zip3_max=hi))
                order += 1
    units = pd.DataFrame(rows)
    missing = set(cfg.US_STATES_DC) - set(units["state"])
    if missing:
        raise RuntimeError(f"States not assigned to any district: {sorted(missing)}")
    return units


def impute_zip(dp: pd.DataFrame) -> pd.DataFrame:
    """Prescribers without a CMS ZIP get the most common ZIP of their city/state, else their state."""
    dp = dp.copy()
    dp["zip_imputed"] = dp["zip5"].isna()
    has = dp[~dp["zip_imputed"]]
    city_mode = has.groupby(["state", "city"])["zip5"].agg(lambda s: s.mode().iat[0])
    state_mode = has.groupby("state")["zip5"].agg(lambda s: s.mode().iat[0])
    miss = dp["zip_imputed"]
    dp.loc[miss, "zip5"] = [city_mode.get((s, c), state_mode.get(s)) for s, c in
                            zip(dp.loc[miss, "state"], dp.loc[miss, "city"])]
    return dp


def build_alignment(dp: pd.DataFrame, fact: pd.DataFrame, prod: pd.DataFrame):
    units = geography_units()
    dp = impute_zip(dp)
    dp["zip3_int"] = dp["zip5"].str[:3].astype(int)
    # Alignment is ZIP-based: each ZIP takes the majority state of its prescribers, so a ZIP
    # never lands in two districts even when a prescriber's drug-file state disagrees.
    zip_state = dp.groupby("zip5")["state"].agg(lambda s: s.value_counts().index[0])
    dp["align_state"] = dp["zip5"].map(zip_state)

    # District by state (+ ZIP3 range for split states)
    m = dp[["npi", "align_state", "zip3_int"]].rename(columns={"align_state": "state"}).merge(units, on="state")
    m = m[(m["zip3_int"] >= m["zip3_min"]) & (m["zip3_int"] <= m["zip3_max"])]
    if m["npi"].duplicated().any() or len(m) != len(dp):
        raise RuntimeError("District lookup is not one-to-one")
    dp = dp.merge(m[["npi", "region_id", "region_name", "district_id", "district_name", "unit_order"]], on="npi")

    basis = fact[fact["year"].eq(cfg.ALIGNMENT_BASIS_YEAR)].groupby("npi")["trx"].sum()
    dp["basis_trx"] = dp["npi"].map(basis).fillna(0).astype(np.int64)

    # Territories per district: largest remainder on volume
    dvol = dp.groupby("district_id")["basis_trx"].sum().sort_index()
    k = largest_remainder(np.array([cfg.N_TERRITORIES]), (dvol / dvol.sum()).values[None, :])[0]
    k_by_d = dict(zip(dvol.index, k))

    # Cut each district's ZIP5 sequence into k equal-volume chunks (midpoint rule)
    z = (dp.groupby(["district_id", "unit_order", "zip5"], as_index=False)["basis_trx"].sum()
         .sort_values(["district_id", "unit_order", "zip5"]))
    parts = []
    for did, g in z.groupby("district_id", sort=True):
        kd = k_by_d[did]
        mid = g["basis_trx"].cumsum() - g["basis_trx"] / 2
        idx = np.clip(np.floor(mid / g["basis_trx"].sum() * kd).astype(int), 0, kd - 1)
        parts.append(g.assign(territory_id=[f"{did}-T{i + 1:02d}" for i in idx]))
    zip_terr = pd.concat(parts)[["zip5", "district_id", "territory_id"]]
    if zip_terr.duplicated(["zip5", "district_id"]).any():
        raise RuntimeError("ZIP mapped to two territories")
    dp = dp.merge(zip_terr, on=["zip5", "district_id"])

    # Territory names: top-volume city + state; duplicates get (2), (3)...
    cityvol = dp.groupby(["territory_id", "city", "state"])["basis_trx"].sum().reset_index()
    top = cityvol.sort_values(["territory_id", "basis_trx"], ascending=[True, False]).drop_duplicates("territory_id")
    top["base_name"] = top["city"] + ", " + top["state"]
    top["n"] = top.sort_values("territory_id").groupby("base_name").cumcount() + 1
    top["territory_name"] = np.where(top["n"] > 1, top["base_name"] + " (" + top["n"].astype(str) + ")",
                                     top["base_name"])
    return dp, zip_terr, top[["territory_id", "territory_name"]], k_by_d


# =========================================================================== #
# 2. Roster
# =========================================================================== #
def build_roster(terr: pd.DataFrame):
    fake = Faker("en_US")
    Faker.seed(cfg.RANDOM_SEED)
    rng = RNG["roster"]
    used: set[str] = set()

    def person():
        while True:
            fn, ln = fake.first_name(), fake.last_name()
            if f"{fn} {ln}" not in used:
                used.add(f"{fn} {ln}")
                base = f"{fn}.{ln}".lower().replace(" ", "").replace("'", "")
                return fn, ln, f"{base}@{cfg.EMAIL_DOMAIN}"

    # ---- managers ----
    mgr = []
    for title, mid in [("VP, Sales", "N01"), ("Director, Sales Operations & IC", "N02"), ("IC Analyst", "N03")]:
        fn, ln, em = person()
        mgr.append(dict(manager_id=mid, first_name=fn, last_name=ln, email=em, title=title,
                        role="National", region_id=None, district_id=None, reports_to="N01" if mid != "N01" else None))
    for rid, r in cfg.REGIONS.items():
        fn, ln, em = person()
        mgr.append(dict(manager_id=f"RD-{rid}", first_name=fn, last_name=ln, email=em,
                        title=f"Regional Director, {r['name']}", role="Regional Director",
                        region_id=rid, district_id=None, reports_to="N01"))
        for did, (dname, _) in r["districts"].items():
            fn, ln, em = person()
            mgr.append(dict(manager_id=f"DM-{did}", first_name=fn, last_name=ln, email=em,
                            title=f"District Manager, {dname}", role="District Manager",
                            region_id=rid, district_id=did, reports_to=f"RD-{rid}"))
    managers = pd.DataFrame(mgr)

    # ---- reps: one incumbent per territory ----
    tc = cfg.TENURE_GAMMA
    terr = terr.sort_values("territory_id").reset_index(drop=True)
    tenure = np.clip(rng.gamma(tc["shape"], tc["scale"], len(terr)), tc["min_years"], tc["max_years"])
    reps = []
    for i, t in terr.iterrows():
        fn, ln, em = person()
        hire = PLAN_START - timedelta(days=int(tenure[i] * 365.25))
        reps.append(dict(first_name=fn, last_name=ln, email=em, territory_id=t["territory_id"],
                         district_id=t["district_id"], region_id=t["region_id"],
                         hire_date=hire, termination_date=None))

    # ---- vacancies: incumbent leaves, replacement starts after a gap ----
    vrng = RNG["vacancy"]
    districts = sorted(terr["district_id"].unique())
    vac_districts = vrng.choice(districts, cfg.N_VACANCIES, replace=False)
    vacancies = []
    span = (date(cfg.PLAN_YEAR, 9, 30) - date(cfg.PLAN_YEAR - 1, 11, 1)).days
    for d in sorted(vac_districts):
        cands = terr.index[terr["district_id"].eq(d)]
        i = int(vrng.choice(cands))
        leave = date(cfg.PLAN_YEAR - 1, 11, 1) + timedelta(days=int(vrng.integers(0, span)))
        gap = int(vrng.integers(*cfg.VACANCY_GAP_DAYS))
        start = leave + timedelta(days=gap)
        reps[i]["termination_date"] = leave
        if reps[i]["hire_date"] >= leave:  # keep tenure positive
            reps[i]["hire_date"] = leave - timedelta(days=400)
        vac = dict(territory_id=reps[i]["territory_id"], departed_rep_index=i, last_day=leave,
                   replacement_start=start if start <= PLAN_END else None,
                   vacant_days_in_plan_year=overlap_days(leave + timedelta(days=1), min(start, PLAN_END + timedelta(days=1)) - timedelta(days=1), PLAN_START, PLAN_END))
        if start <= PLAN_END:
            fn, ln, em = person()
            reps.append(dict(first_name=fn, last_name=ln, email=em, territory_id=reps[i]["territory_id"],
                             district_id=reps[i]["district_id"], region_id=reps[i]["region_id"],
                             hire_date=start, termination_date=None))
        vacancies.append(vac)

    reps = pd.DataFrame(reps)
    reps.insert(0, "rep_id", [f"REP{i + 1:03d}" for i in range(len(reps))])
    reps["rep_name"] = reps["first_name"] + " " + reps["last_name"]
    reps["manager_id"] = "DM-" + reps["district_id"]
    end = reps["termination_date"].fillna(PLAN_END)
    reps["tenure_years"] = ((pd.to_datetime(end) - pd.to_datetime(reps["hire_date"])).dt.days / 365.25).round(1)
    bs = cfg.BASE_SALARY
    yrs_at_plan = ((pd.Timestamp(PLAN_START) - pd.to_datetime(reps["hire_date"])).dt.days / 365.25).clip(lower=0)
    sal = bs["start"] + bs["per_year_tenure"] * yrs_at_plan.clip(upper=15) + rng.normal(0, bs["sd"], len(reps))
    reps["base_salary"] = (np.clip(sal, bs["min"], bs["max"]) / 500).round() * 500
    reps["target_incentive_annual"] = cfg.TARGET_INCENTIVE_ANNUAL
    reps["status_at_plan_year_end"] = np.where(reps["termination_date"].notna(), "Terminated", "Active")
    reps["is_new_hire_plan_year"] = pd.to_datetime(reps["hire_date"]).dt.year.eq(cfg.PLAN_YEAR)

    assign = reps[["rep_id", "territory_id", "hire_date", "termination_date"]].rename(
        columns={"hire_date": "start_date", "termination_date": "end_date"})
    vac = pd.DataFrame(vacancies)
    vac["departed_rep_id"] = reps.loc[vac["departed_rep_index"], "rep_id"].values
    vac = vac.drop(columns="departed_rep_index")
    return reps, managers, assign, vac


def coverage_by_month(assign: pd.DataFrame, territories: list[str]) -> pd.DataFrame:
    """Per territory x 2024 month: covered fraction (any active rep) and the rep-level detail."""
    rows = []
    for ms in month_starts(cfg.PLAN_YEAR):
        me = ms + timedelta(days=days_in_month(ms) - 1)
        for a in assign.itertuples():
            end = a.end_date if pd.notna(a.end_date) else PLAN_END
            d = overlap_days(a.start_date, end, ms, me)
            if d:
                rows.append(dict(month_start=ms, territory_id=a.territory_id, rep_id=a.rep_id,
                                 active_days=d, active_frac=d / days_in_month(ms), start_date=a.start_date))
    rep_month = pd.DataFrame(rows)
    cov = rep_month.groupby(["territory_id", "month_start"])["active_frac"].sum().clip(upper=1)
    idx = pd.MultiIndex.from_product([territories, month_starts(cfg.PLAN_YEAR)], names=["territory_id", "month_start"])
    cov = cov.reindex(idx, fill_value=0).rename("covered_frac").reset_index()
    return cov, rep_month


# =========================================================================== #
# 3. Monthly Rx split
# =========================================================================== #
def denton_profiles(fact: pd.DataFrame, prod: pd.DataFrame, align: pd.DataFrame,
                    territories: list[str]) -> tuple[np.ndarray, list[int]]:
    """Smooth monthly trend per territory x product across all CMS years (Denton, additive first differences).

    Minimises the sum of squared month-to-month changes subject to each year's months summing to the
    territory-product annual TRx, so December -> January is continuous at territory level, not just
    nationally. (A national-only profile made fast-growing territories step up every January, which
    inflated Q1 quarter-over-quarter share change.) All cells share one KKT matrix, so the 2,160 solves
    are a single multi-right-hand-side solve.

    Returns P[territory, product, year, month] (within-year weights summing to 1) and the year list.
    """
    years = sorted(fact["year"].unique())
    pids = prod["product_id"].tolist()
    ny, n, nt, npd = len(years), 12 * len(years), len(territories), len(pids)
    D = np.diff(np.eye(n), axis=0)
    C = np.kron(np.eye(ny), np.ones((1, 12)))
    K = np.block([[2 * D.T @ D, C.T], [C, np.zeros((ny, ny))]])
    cell = (fact.merge(align[["npi", "territory_id"]], on="npi")
            .groupby(["territory_id", "product_id", "year"])["trx"].sum())
    idx = pd.MultiIndex.from_product([territories, pids, years], names=cell.index.names)
    A = cell.reindex(idx, fill_value=0).to_numpy(dtype=float).reshape(nt * npd, ny).T   # (ny, cells)
    X = np.linalg.solve(K, np.vstack([np.zeros((n, nt * npd)), A]))[:n]              # (n, cells)
    X = X.T.reshape(nt, npd, ny, 12)
    floor = (A.T.reshape(nt, npd, ny) / 12 * cfg.DENTON_FLOOR)[..., None]
    X = np.maximum(X, floor)                                    # no negative months on steep declines
    tot = X.sum(axis=3, keepdims=True)
    X = np.where(tot > 0, X / np.where(tot > 0, tot, 1), 1 / 12)
    return X, years


def split_monthly(fact: pd.DataFrame, align: pd.DataFrame, prod: pd.DataFrame, cov: pd.DataFrame,
                  territories: list[str]) -> dict[int, pd.DataFrame]:
    rng = RNG["monthly"]
    season = np.array(cfg.SEASONALITY)
    our_id = int(prod.loc[prod["is_our_brand"], "product_id"].iloc[0])
    t_index = {t: i for i, t in enumerate(territories)}
    p_index = {p: i for i, p in enumerate(prod["product_id"])}
    prof, years = denton_profiles(fact, prod, align, territories)
    out = {}
    for year in cfg.MONTHLY_YEARS:
        f = fact[fact["year"].eq(year)].merge(align[["npi", "territory_id"]], on="npi")
        noise = np.clip(1 + rng.normal(0, cfg.TERRITORY_MONTH_NOISE_SD, (len(territories), 12)), 0.85, 1.15)
        ti = f["territory_id"].map(t_index).values
        w = season * 12 * prof[ti, f["product_id"].map(p_index).values, years.index(year)] * noise[ti]
        if year == cfg.PLAN_YEAR:  # Respivra dips while a territory is uncovered
            vac = 1 - cov.pivot(index="territory_id", columns="month_start", values="covered_frac").loc[territories].values
            dip = 1 - (1 - cfg.VACANCY_RESPIVRA_DIP) * vac
            ours = f["product_id"].eq(our_id).values
            w[ours] *= dip[f.loc[ours, "territory_id"].map(t_index).values]
        p = w / w.sum(axis=1, keepdims=True)

        trx_m = rng.multinomial(f["trx"].values, p)
        share = np.divide(trx_m, f["trx"].values[:, None], dtype=float)
        fills_m = largest_remainder(np.rint(f["fills_30day"].values * 10).astype(np.int64), share) / 10
        cost_m = largest_remainder(np.rint(f["drug_cost"].values * 100).astype(np.int64), share) / 100

        months = np.array(month_starts(year), dtype="datetime64[D]")
        long = pd.DataFrame({
            "month_start": np.tile(months, len(f)),
            "npi": np.repeat(f["npi"].values, 12),
            "product_id": np.repeat(f["product_id"].values.astype("int16"), 12),
            "trx": trx_m.ravel().astype("int32"),
            "fills_30day": fills_m.ravel(),
            "drug_cost": cost_m.ravel(),
        })
        long = long[long["trx"] > 0].reset_index(drop=True)
        out[year] = long
        log.info("Monthly %d: %d annual rows -> %d monthly rows", year, len(f), len(long))
    return out


# =========================================================================== #
# 4. Quotas
# =========================================================================== #
def build_quotas(fact: pd.DataFrame, align: pd.DataFrame, prod: pd.DataFrame, terr: pd.DataFrame,
                 vac: pd.DataFrame):
    rng = RNG["quota"]
    our_id = int(prod.loc[prod["is_our_brand"], "product_id"].iloc[0])
    base_year = cfg.PLAN_YEAR - 1
    f = fact[fact["year"].eq(base_year)].merge(align[["npi", "territory_id"]], on="npi")
    b = pd.DataFrame({
        "respivra_trx_py": f[f["product_id"].eq(our_id)].groupby("territory_id")["trx"].sum(),
        "market_trx_py": f.groupby("territory_id")["trx"].sum(),
    }).reindex(terr["territory_id"]).fillna(0)
    goal = int(round(b["respivra_trx_py"].sum() * (1 + cfg.QUOTA_GOAL_GROWTH)))
    w = cfg.QUOTA_HISTORY_WEIGHT
    b["quota_share_formula"] = (w * b["respivra_trx_py"] / b["respivra_trx_py"].sum()
                                + (1 - w) * b["market_trx_py"] / b["market_trx_py"].sum())
    b["quota_formula"] = goal * b["quota_share_formula"]

    # Deliberately mis-set quotas: one high + one low per region, never in a vacancy territory
    tr = terr.set_index("territory_id")
    eligible = tr.index.difference(vac["territory_id"])
    misset = []
    regions = sorted(tr["region_id"].unique())
    plan = ["high"] * cfg.N_MISSET_HIGH + ["low"] * cfg.N_MISSET_LOW
    taken: set[str] = set()
    for i, kind in enumerate(plan):
        reg = regions[i % len(regions)]
        pool = [t for t in eligible if tr.at[t, "region_id"] == reg and t not in taken]
        t = str(rng.choice(pool))
        taken.add(t)
        lo, hi = cfg.MISSET_HIGH_RANGE if kind == "high" else cfg.MISSET_LOW_RANGE
        misset.append(dict(territory_id=t, direction=kind, multiplier=round(float(rng.uniform(lo, hi)), 3)))
    ms = pd.DataFrame(misset).set_index("territory_id")
    b["multiplier"] = 1.0
    b.loc[ms.index, "multiplier"] = ms["multiplier"]
    adj = b["quota_formula"] * b["multiplier"]
    others = b.index.difference(ms.index)
    scale = (goal - adj[ms.index].sum()) / b.loc[others, "quota_formula"].sum()
    adj[others] = b.loc[others, "quota_formula"] * scale
    annual = largest_remainder(np.array([goal]), (adj / adj.sum()).values[None, :])[0]
    b["quota_annual"] = annual
    b["quota_vs_formula"] = (b["quota_annual"] / b["quota_formula"]).round(4)

    # Quarterly phasing: seasonality x growth ramp at the goal growth rate
    season = np.array(cfg.SEASONALITY) * np.exp(np.log(1 + cfg.QUOTA_GOAL_GROWTH) * (np.arange(12) - 5.5) / 12)
    qw = season.reshape(4, 3).sum(axis=1)
    qw = qw / qw.sum()
    q = largest_remainder(b["quota_annual"].values.astype(np.int64), np.tile(qw, (len(b), 1)))
    quota = pd.DataFrame({
        "territory_id": np.repeat(b.index.values, 4),
        "year": cfg.PLAN_YEAR,
        "quarter": np.tile([1, 2, 3, 4], len(b)),
        "quarter_start": np.tile([date(cfg.PLAN_YEAR, m, 1) for m in (1, 4, 7, 10)], len(b)),
        "quota_trx": q.ravel(),
    })
    basis = b.drop(columns=["multiplier"]).reset_index().rename(columns={"index": "territory_id"})
    basis = basis[["territory_id", "respivra_trx_py", "market_trx_py", "quota_share_formula",
                   "quota_formula", "quota_annual", "quota_vs_formula"]]
    basis["quota_formula"] = basis["quota_formula"].round(1)
    return quota, basis, ms.reset_index(), goal, qw


# =========================================================================== #
# 5. Calls
# =========================================================================== #
def build_calls(align: pd.DataFrame, fact: pd.DataFrame, prod: pd.DataFrame, reps: pd.DataFrame,
                rep_month: pd.DataFrame):
    rng, erng = RNG["calls"], RNG["effort"]
    our_id = int(prod.loc[prod["is_our_brand"], "product_id"].iloc[0])

    # Call plan from alignment-basis-year volume
    a = align[["npi", "territory_id", "basis_trx", "last_year"]].copy()
    a = a.sort_values(["territory_id", "basis_trx", "npi"], ascending=[True, False, True])
    a["rank_in_territory"] = a.groupby("territory_id").cumcount() + 1
    a["target_tier"], a["planned_calls_per_month"] = "Non-target", 0.0
    lo = 0
    for tier, n, freq in cfg.CALL_TIERS:
        sel = (a["rank_in_territory"] > lo) & (a["rank_in_territory"] <= lo + n) & (a["basis_trx"] > 0)
        a.loc[sel, ["target_tier", "planned_calls_per_month"]] = [tier, freq]
        lo += n

    # Rep effort: loosely tied to real territory Respivra growth, plus noise and exceptions
    f = fact[fact["product_id"].eq(our_id) & fact["year"].isin([cfg.PLAN_YEAR - 1, cfg.PLAN_YEAR])]
    g = f.merge(align[["npi", "territory_id"]], on="npi").pivot_table(
        index="territory_id", columns="year", values="trx", aggfunc="sum")
    growth = g[cfg.PLAN_YEAR] / g[cfg.PLAN_YEAR - 1] - 1
    z = (growth - growth.mean()) / growth.std()
    e = cfg.EFFORT
    reps = reps.copy()
    reps["territory_growth_z"] = reps["territory_id"].map(z)
    reps["effort_index"] = np.clip(1 + e["growth_beta"] * reps["territory_growth_z"]
                                   + erng.normal(0, e["noise_sd"], len(reps)), e["min"], e["max"])
    full_year = reps[(reps["hire_date"] <= PLAN_START) & reps["termination_date"].isna()]
    q1, q3 = growth.quantile([0.25, 0.75])
    low_g = full_year[full_year["territory_id"].map(growth) <= q1]["rep_id"].values
    high_g = full_year[full_year["territory_id"].map(growth) >= q3]["rep_id"].values
    busy = erng.choice(low_g, cfg.N_EFFORT_EXCEPTIONS, replace=False)
    lean = erng.choice(high_g, cfg.N_EFFORT_EXCEPTIONS, replace=False)
    reps.loc[reps["rep_id"].isin(busy), "effort_index"] = erng.uniform(1.20, 1.25, len(busy))
    reps.loc[reps["rep_id"].isin(lean), "effort_index"] = erng.uniform(0.70, 0.75, len(lean))
    reps["effort_index"] = reps["effort_index"].round(3)
    effort = reps.set_index("rep_id")["effort_index"]

    targets = a[a["target_tier"].ne("Non-target")]
    nontarget = a[a["target_tier"].eq("Non-target") & (a["last_year"] >= cfg.ALIGNMENT_BASIS_YEAR)]
    nt_by_t = {t: g["npi"].values for t, g in nontarget.groupby("territory_id")}
    tg_by_t = {t: g for t, g in targets.groupby("territory_id")}
    mf = cfg.CALL_MONTH_FACTOR
    ramp = cfg.NEW_HIRE_RAMP
    parts = []
    for rm in rep_month.sort_values(["month_start", "territory_id", "rep_id"]).itertuples():
        months_in = (rm.month_start.year - rm.start_date.year) * 12 + rm.month_start.month - rm.start_date.month
        ramp_f = ramp[months_in] if 0 <= months_in < len(ramp) else 1.0
        mult = effort[rm.rep_id] * ramp_f * mf[rm.month_start.month - 1] * rm.active_frac
        tg = tg_by_t[rm.territory_id]
        calls = rng.poisson(tg["planned_calls_per_month"].values * mult)
        df = pd.DataFrame({"npi": tg["npi"].values, "calls": calls, "target_tier": tg["target_tier"].values})
        n_nt = rng.poisson(cfg.NON_TARGET_CALLS_PER_MONTH * mult)
        pool = nt_by_t.get(rm.territory_id, np.array([]))
        if n_nt and len(pool):
            picks, cnt = np.unique(rng.choice(pool, n_nt), return_counts=True)
            df = pd.concat([df, pd.DataFrame({"npi": picks, "calls": cnt, "target_tier": "Non-target"})])
        df = df[df["calls"] > 0]
        df.insert(0, "month_start", rm.month_start)
        df.insert(1, "rep_id", rm.rep_id)
        df.insert(2, "territory_id", rm.territory_id)
        parts.append(df)
    calls = pd.concat(parts, ignore_index=True)
    calls["calls"] = calls["calls"].astype("int16")
    exceptions = ([dict(rep_id=r, pattern="High effort, low territory growth") for r in busy]
                  + [dict(rep_id=r, pattern="Low effort, high territory growth") for r in lean])
    plan_cols = a[["npi", "territory_id", "rank_in_territory", "target_tier", "planned_calls_per_month"]]
    return calls, plan_cols, reps, exceptions


# =========================================================================== #
# 6. Small dimensions
# =========================================================================== #
def build_dim_date() -> pd.DataFrame:
    d = pd.date_range(f"{min(cfg.CMS_DATASETS)}-01-01", f"{cfg.PLAN_YEAR}-12-31", freq="D")
    return pd.DataFrame({
        "date": d.date,
        "year": d.year, "quarter": d.quarter, "month": d.month,
        "month_name": d.strftime("%B"), "month_short": d.strftime("%b"),
        "year_month": d.strftime("%Y-%m"),
        "year_quarter": d.year.astype(str) + "-Q" + d.quarter.astype(str),
        "month_start": d.to_period("M").start_time.date,
        "quarter_start": d.to_period("Q").start_time.date,
        "day_of_week": d.day_name(), "is_weekday": d.day_of_week < 5,
        "is_plan_year": d.year == cfg.PLAN_YEAR,
    })


def build_sec_access(managers: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for m in managers.itertuples():
        rows.append(dict(user_email=m.email, user_name=f"{m.first_name} {m.last_name}", role=m.role,
                         region_id=m.region_id, district_id=m.district_id))
    return pd.DataFrame(rows)


# =========================================================================== #
# Main
# =========================================================================== #
def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    OUT.mkdir(parents=True, exist_ok=True)
    P = cfg.DATA_PROCESSED
    fact = pd.read_parquet(P / "fact_rx_annual.parquet")
    dp = pd.read_parquet(P / "dim_prescriber.parquet")
    prod = pd.read_csv(P / "dim_product.csv")
    if "zip5" not in dp.columns:
        raise RuntimeError("dim_prescriber has no zip5; run 01b_extract_provider_geo.py then 02_clean_cms.py")
    our_id = int(prod.loc[prod["is_our_brand"], "product_id"].iloc[0])

    # 1. Alignment
    align, zip_terr, names, k_by_d = build_alignment(dp, fact, prod)
    terr = (align.groupby("territory_id")
            .agg(district_id=("district_id", "first"), district_name=("district_name", "first"),
                 region_id=("region_id", "first"), region_name=("region_name", "first"),
                 n_prescribers=("npi", "size"), n_zip5=("zip5", "nunique"),
                 market_trx_basis=("basis_trx", "sum"),
                 primary_state=("state", lambda s: s.value_counts().index[0]),
                 states=("state", lambda s: ", ".join(sorted(s.unique()))),
                 pct_prescribers_metro=("urbanicity", lambda s: round(float((s == "Metropolitan").mean()), 4)))
            .reset_index().merge(names, on="territory_id"))
    territories = terr["territory_id"].tolist()
    log.info("Alignment: %d territories; basis TRx min %d / max %d", len(terr),
             terr["market_trx_basis"].min(), terr["market_trx_basis"].max())

    # 2. Roster
    reps, managers, assign, vac = build_roster(terr)
    cov, rep_month = coverage_by_month(assign, territories)

    # 3. Monthly Rx
    monthly = split_monthly(fact, align, prod, cov, territories)

    # 4. Quotas
    quota, basis, misset, goal, qw = build_quotas(fact, align, prod, terr, vac)

    # 5. Calls
    calls, call_plan, reps, effort_exceptions = build_calls(align, fact, prod, reps, rep_month)

    # 6. Dimensions
    dim_date = build_dim_date()
    sec = build_sec_access(managers)
    current = reps[reps["termination_date"].isna()].set_index("territory_id")["rep_id"]
    terr["current_rep_id"] = terr["territory_id"].map(current)
    terr["manager_id"] = "DM-" + terr["district_id"]
    py = cfg.ALIGNMENT_BASIS_YEAR
    tb = basis.set_index("territory_id")
    terr[f"respivra_trx_{py}"] = terr["territory_id"].map(tb["respivra_trx_py"]).astype(int)
    terr = terr.rename(columns={"market_trx_basis": f"market_trx_{py}"})
    terr[f"respivra_share_{py}"] = (terr[f"respivra_trx_{py}"] / terr[f"market_trx_{py}"]).round(4)
    terr = terr[["territory_id", "territory_name", "district_id", "district_name", "region_id", "region_name",
                 "manager_id", "current_rep_id", "primary_state", "states", "n_zip5", "n_prescribers",
                 "pct_prescribers_metro", f"market_trx_{py}", f"respivra_trx_{py}", f"respivra_share_{py}"]]
    prescriber_alignment = align[["npi", "zip5", "zip_imputed", "territory_id"]].merge(
        call_plan.drop(columns="territory_id"), on="npi")
    vac_out = vac.copy()

    # ======================= Validation =================================== #
    checks = {}
    # alignment
    checks["territory_count_120"] = len(terr) == cfg.N_TERRITORIES
    checks["district_count_12"] = terr["district_id"].nunique() == 12
    checks["every_prescriber_one_territory"] = (prescriber_alignment["npi"].is_unique
                                                 and len(prescriber_alignment) == len(dp))
    vol = terr[f"market_trx_{py}"]
    checks["territory_balance_within_plus_minus_15pct"] = bool(((vol / vol.mean()).between(0.85, 1.15)).all())
    # monthly reconciliation
    for y, m in monthly.items():
        ann = fact[fact["year"].eq(y)].set_index(["npi", "product_id"])
        mm = m.groupby(["npi", "product_id"])[["trx", "fills_30day", "drug_cost"]].sum()
        j = ann[["trx", "fills_30day", "drug_cost"]].join(mm.add_suffix("_m"), how="left").fillna(0)
        checks[f"monthly_{y}_trx_reconciles_exactly"] = bool((j["trx"] == j["trx_m"]).all())
        checks[f"monthly_{y}_fills_reconcile"] = bool(np.allclose(j["fills_30day"], j["fills_30day_m"], atol=0.051))
        checks[f"monthly_{y}_cost_reconciles"] = bool(np.allclose(j["drug_cost"], j["drug_cost_m"], atol=0.0051))
        q = m.assign(q=pd.to_datetime(m["month_start"]).dt.quarter).groupby("q")["trx"].sum()
        checks[f"monthly_{y}_quarters_sum_to_annual"] = int(q.sum()) == int(ann["trx"].sum())
    # Year boundary is continuous at territory level: Dec->Jan share change no larger than a normal month
    mm = pd.concat(monthly.values()).merge(align[["npi", "territory_id"]], on="npi")
    mm["r"] = np.where(mm["product_id"].eq(our_id), mm["trx"], 0)
    g = mm.groupby(["territory_id", "month_start"])[["r", "trx"]].sum()
    sh = (g["r"] / g["trx"]).unstack().sort_index(axis=1)
    step = sh.diff(axis=1).abs() * 100
    jan = step[pd.Timestamp(f"{cfg.PLAN_YEAR}-01-01")].median()
    other = step.drop(columns=[sh.columns[0], pd.Timestamp(f"{cfg.PLAN_YEAR}-01-01")]).stack().median()
    log.info("Territory share step Dec->Jan median %.2f pts vs other months %.2f pts", jan, other)
    checks["territory_share_continuous_dec_to_jan"] = bool(jan <= 1.5 * other)
    # quotas
    checks["quotas_sum_to_national_goal"] = int(quota["quota_trx"].sum()) == goal
    checks["quarters_sum_to_annual_quota"] = bool(
        (quota.groupby("territory_id")["quota_trx"].sum() == basis.set_index("territory_id")["quota_annual"]).all())
    checks["misset_count_8"] = len(misset) == cfg.N_MISSET_HIGH + cfg.N_MISSET_LOW
    act24 = fact[fact["year"].eq(cfg.PLAN_YEAR) & fact["product_id"].eq(our_id)]["trx"].sum()
    nat_att = act24 / goal
    checks["national_attainment_100_to_106pct"] = bool(1.00 <= nat_att <= 1.06)
    # roster / coverage
    overlap = rep_month.groupby(["territory_id", "month_start"])["active_frac"].sum()
    checks["no_double_coverage"] = bool((overlap <= 1.0 + 1e-9).all())
    checks["vacancies_6"] = len(vac) == cfg.N_VACANCIES
    # calls
    c_terr = calls.merge(prescriber_alignment[["npi", "territory_id"]], on="npi", suffixes=("", "_npi"))
    checks["calls_only_in_own_territory"] = bool((c_terr["territory_id"] == c_terr["territory_id_npi"]).all())
    act = calls.merge(rep_month[["month_start", "rep_id"]], on=["month_start", "rep_id"], how="left", indicator=True)
    checks["calls_only_by_active_reps"] = bool((act["_merge"] == "both").all())
    # proxy name
    text = pd.concat([terr.astype(str).stack(), reps.astype(str).stack(), managers.astype(str).stack()])
    checks["no_proxy_name"] = not text.str.contains("Trelegy", case=False).any()
    passed = all(checks.values())

    # ======================= Write ========================================= #
    terr.to_csv(OUT / "dim_territory.csv", index=False)
    zip_terr[["zip5", "territory_id"]].sort_values("zip5").to_csv(OUT / "zip_territory_alignment.csv", index=False)
    prescriber_alignment.to_parquet(OUT / "prescriber_alignment.parquet", index=False, compression="gzip")
    rep_cols = ["rep_id", "rep_name", "first_name", "last_name", "email", "territory_id", "district_id",
                "region_id", "manager_id", "hire_date", "termination_date", "status_at_plan_year_end",
                "tenure_years", "is_new_hire_plan_year", "base_salary", "target_incentive_annual", "effort_index"]
    reps[rep_cols].to_csv(OUT / "dim_rep.csv", index=False)
    managers.to_csv(OUT / "dim_manager.csv", index=False)
    assign.to_csv(OUT / "rep_territory_assignment.csv", index=False)
    cov.to_csv(OUT / "territory_coverage_monthly.csv", index=False)
    for y, m in monthly.items():
        m.to_parquet(OUT / f"fact_rx_monthly_{y}.parquet", index=False, compression="gzip")
    quota.to_csv(OUT / "fact_quota.csv", index=False)
    basis.to_csv(OUT / "territory_quota_basis.csv", index=False)
    calls.to_parquet(OUT / f"fact_calls_{cfg.PLAN_YEAR}.parquet", index=False, compression="gzip")
    dim_date.to_csv(OUT / "dim_date.csv", index=False)
    sec.to_csv(OUT / "sec_user_access.csv", index=False)

    answer_key = {
        "note": "Planted patterns for the analysis to discover. Not loaded into the Power BI model.",
        "misset_quotas": misset.merge(terr[["territory_id", "territory_name"]]).to_dict(orient="records"),
        "vacancies": json.loads(vac_out.to_json(orient="records", date_format="iso")),
        "effort_exceptions": effort_exceptions,
    }
    (OUT / "_answer_key.json").write_text(json.dumps(answer_key, indent=2, default=str) + "\n")

    files = sorted(p for p in OUT.iterdir() if p.is_file() and not p.name.startswith(".")
                   and p.name != "synthetic_log.json")
    slog = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "random_seed": cfg.RANDOM_SEED, "passed": passed, "checks": checks,
        "national_goal_trx": goal, "actual_respivra_trx_plan_year": int(act24),
        "national_attainment": round(float(nat_att), 4),
        "quarter_phasing": [round(float(x), 4) for x in qw],
        "territories_per_district": {k: int(v) for k, v in k_by_d.items()},
        "territory_basis_trx": {"min": int(vol.min()), "max": int(vol.max()), "mean": round(float(vol.mean()))},
        "reps": int(len(reps)), "zip_imputed_prescribers": int(prescriber_alignment["zip_imputed"].sum()),
        "row_counts": {p.name: (len(pd.read_parquet(p)) if p.suffix == ".parquet" else
                                (sum(1 for _ in p.open()) - 1 if p.suffix == ".csv" else None)) for p in files},
        "file_sha256": {p.name: sha256(p)[:16] for p in files},
    }
    (OUT / "synthetic_log.json").write_text(json.dumps(slog, indent=2, default=str) + "\n")

    # ======================= Report ======================================== #
    print("\n=== Synthetic layer ===")
    print(f"Territories per district: {slog['territories_per_district']}")
    print(f"Territory {py} market TRx: {slog['territory_basis_trx']}")
    print(f"Reps: {len(reps)} ({len(vac)} vacancies) | managers: {len(managers)}")
    print(f"National goal {goal:,} | actual {act24:,} | attainment {nat_att:.1%}")
    print("Rows:", {k: v for k, v in slog["row_counts"].items()})
    print("\n=== Checks ===")
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
