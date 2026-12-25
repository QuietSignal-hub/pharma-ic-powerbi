"""
Phase 5b: DAX reconciliation kit.

1. Re-implements the Plan Simulator DAX in plain Python, the way DAX computes it:
   attainment = respivra_trx / quota_trx from Fact_Payout, share change as stored
   (6 dp), ROUND half away from zero, slider values as exact integers / 100. It checks
   that the simulator reproduces the Python audit copy (fact_payout.csv) for both
   plans and for all six scenarios, before you open Power BI.
2. Computes the headline values every report page should show, written to
   powerbi/qa/expected_values.csv, so visuals can be checked against them one by one.

Run from repo root:  .venv/bin/python scripts/05b_expected_values.py
"""
from __future__ import annotations

import json
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cfg  # noqa: E402

S, P = cfg.DATA_SYNTHETIC, cfg.DATA_PROCESSED
OUT = cfg.ROOT / "powerbi" / "qa"


def dax_round2(x: float) -> float:
    return float(Decimal(repr(float(x))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def sim_curve(a, t, ae, as_, cap, tp=0.5, ds=1.0):
    """Exact transcription of [Sim Comp1 Payout %]."""
    de = max(1.5, ae)
    pae = 1 + (ae - 1) * as_
    pde = pae + (de - ae) * ds
    if a < t:
        p = 0.0
    elif a < 1:
        p = tp + (a - t) * (1 - tp) / (1 - t)
    elif a < ae:
        p = 1 + (a - 1) * as_
    elif a < de:
        p = pae + (a - ae) * ds
    else:
        p = pde + (a - de) * ds
    return min(p, cap)


def sim_rows(fp: pd.DataFrame, grid: pd.DataFrame, t, as_, ae, cap, w, grid_id) -> pd.DataFrame:
    """[Sim Payout % (row)] and ROUND(target_prorated × pct, 2) for every eligible 2024 row."""
    g = grid[grid.plan_id == grid_id]
    w = round(w, 4)
    ws = round(1 - w, 4)
    rows = fp[(fp.plan_id == "2024_CURRENT") & fp.eligible].copy()
    c1 = [sim_curve(r / q, t, ae, as_, cap) for r, q in zip(rows.respivra_trx, rows.quota_trx)]
    c2 = [float(g.loc[(d >= g.share_change_from_pts) & (d < g.share_change_to_pts), "payout_pct"].max())
          for d in rows.share_change_pts]
    rows["sim_pct"] = [min(w * a + ws * b, cap) for a, b in zip(c1, c2)]
    rows["sim_comp1"] = c1
    rows["sim_amount"] = [dax_round2(tp * p) for tp, p in zip(rows.target_prorated, rows.sim_pct)]
    return rows


def plan_settings(plan: dict) -> dict:
    c = plan["curve"]
    return dict(t=c["threshold"], as_=c["accel_slope"], ae=c["accel_end"], cap=c["cap"], w=plan["weights"]["attainment"])


def rls_expected(m: pd.DataFrame, our: int, quota: pd.DataFrame, fp: pd.DataFrame) -> pd.DataFrame:
    """Headline numbers each RLS scope must see (fictional users only; real logins never appear here)."""
    ter = pd.read_csv(S / "dim_territory.csv")
    reps = pd.read_csv(S / "dim_rep.csv")
    sec = pd.read_csv(S / "sec_user_access.csv")
    al = pd.read_parquet(S / "prescriber_alignment.parquet")[["npi", "territory_id"]]
    m24 = m[m.year == 2024].merge(al, on="npi")
    fp24 = fp[fp.plan_id == "2024_CURRENT"]
    scopes = [("National", "ALL", "All regions", ter.territory_id)]
    for r, g in ter.groupby("region_id"):
        scopes.append(("Regional Director", r, g.region_name.iloc[0], g.territory_id))
    for d, g in ter.groupby("district_id"):
        scopes.append(("District Manager", d, g.district_name.iloc[0], g.territory_id))
    rows = []
    for role, sid, name, tids in scopes:
        tids = set(tids)
        x = m24[m24.territory_id.isin(tids)]
        resp, mkt = x.loc[x.product_id == our, "trx"].sum(), x.trx.sum()
        q = quota.loc[quota.territory_id.isin(tids), "quota_trx"].sum()
        pay = fp24.loc[fp24.territory_id.isin(tids), "payout_amount"].sum()
        col = "region_id" if role == "Regional Director" else "district_id"
        user = (sec.loc[sec.role.eq(role), "user_email"].iloc[0] if role == "National"
                else sec.loc[sec.role.eq(role) & sec[col].eq(sid), "user_email"].iloc[0])
        nreps = len(reps) if role == "National" else int(reps[col].eq(sid).sum())
        budget = 8750 * len(tids) * 4
        rows.append(dict(role=role, scope_id=sid, scope_name=name, example_user=user,
                         territories_visible=len(tids), reps_visible=nreps, respivra_trx_2024=int(resp),
                         market_trx_2024=int(mkt), respivra_share_2024=round(resp / mkt, 6),
                         attainment=round(resp / q, 6), ic_payout_2024_plan=round(pay, 2), ic_budget=budget,
                         spend_vs_budget=round(pay / budget, 6)))
    return pd.DataFrame(rows)


def main() -> int:
    fp = pd.read_csv(S / "fact_payout.csv")
    grid = pd.read_csv(S / "dim_share_grid.csv")
    points = pd.read_csv(S / "pay_curve_points.csv")
    scen = pd.read_csv(S / "scenario_results.csv").set_index("plan_id")
    checks = []

    # ---- 1. simulator vs audit copy ------------------------------------------------
    sims = {}
    for pid, plan in cfg.IC_PLANS.items():
        s = plan_settings(plan)
        rows = sim_rows(fp, grid, s["t"], s["as_"], s["ae"], s["cap"], s["w"], pid)
        audit = fp[(fp.plan_id == pid) & fp.eligible].set_index(["rep_id", "quarter"])["payout_amount"]
        diff = rows.set_index(["rep_id", "quarter"])["sim_amount"] - audit
        sims[pid] = rows
        checks.append((f"sim_equals_audit_{pid}", diff.abs().max() <= 0.01 and abs(diff.sum()) <= 0.05,
                       f"total diff ${diff.sum():.2f}, worst row ${diff.abs().max():.2f}, rows off by a cent: {(diff.abs() > 0.004).sum()}"))

    base = cfg.IC_PLANS["2024_CURRENT"]
    for sid, sc in cfg.IC_SCENARIOS.items():
        curve = {**base["curve"], **sc.get("curve", {})}
        weights = {**base["weights"], **sc.get("weights", {})}
        total_cap = sc.get("total_cap", base["total_cap"])
        if total_cap != curve["cap"]:
            checks.append((f"sim_scenario_{sid}", True, "skipped: total cap differs from curve cap (not a simulator lever)"))
            continue
        rows = sim_rows(fp, grid, curve["threshold"], curve["accel_slope"], curve["accel_end"], curve["cap"],
                        weights["attainment"], "2024_CURRENT")
        got, exp = rows.sim_amount.sum(), scen.loc[sid, "ic_spend"]
        checks.append((f"sim_scenario_{sid}", abs(got - exp) <= 0.05, f"sim ${got:,.2f} vs python ${exp:,.2f}"))

    c = base["curve"]
    p24 = points[points.plan_id == "2024_CURRENT"]
    cdiff = max(abs(sim_curve(a, c["threshold"], c["accel_end"], c["accel_slope"], c["cap"]) - v)
                for a, v in zip(p24.attainment, p24.payout_pct))
    checks.append(("sim_curve_equals_stored_curve_2024", cdiff <= 0.00005, f"max diff {cdiff:.6f}"))

    # ---- 2. expected headline values -----------------------------------------------
    prod = pd.read_csv(P / "dim_product.csv")
    our = int(prod.loc[prod.is_our_brand, "product_id"].iloc[0])
    m = pd.concat([pd.read_parquet(S / f"fact_rx_monthly_{y}.parquet") for y in (2023, 2024)])
    m["year"] = pd.to_datetime(m.month_start).dt.year
    yr = m.groupby("year").trx.sum()
    yr_r = m[m.product_id == our].groupby("year").trx.sum()
    ann = pd.read_parquet(P / "fact_rx_annual.parquet", columns=["year", "product_id", "trx"])
    recon_monthly = int(m.trx.sum() - ann[ann.year.isin([2023, 2024])].trx.sum())
    checks.append(("monthly_equals_annual_trx_2023_2024", recon_monthly == 0, f"diff {recon_monthly}"))

    quota = pd.read_csv(S / "fact_quota.csv")
    al = pd.read_parquet(S / "prescriber_alignment.parquet")
    ter = pd.read_csv(S / "dim_territory.csv")
    m24 = m[(m.year == 2024) & (m.product_id == our)].merge(al[["npi", "territory_id"]], on="npi") \
        .merge(ter[["territory_id", "region_name"]], on="territory_id")
    q_reg = quota.merge(ter[["territory_id", "region_name"]], on="territory_id").groupby("region_name").quota_trx.sum()
    att_reg = (m24.groupby("region_name").trx.sum() / q_reg)
    t_att = m24.groupby("territory_id").trx.sum() / quota.groupby("territory_id").quota_trx.sum()

    calls = pd.read_parquet(S / "fact_calls_2024.parquet")
    dp = pd.read_parquet(P / "dim_prescriber.parquet")
    bench = dp.respivra_trx_2024.sum() / dp.market_trx_2024.sum()
    hp = dp[(dp.decile_2024 >= 8) & (dp.respivra_share_2024 < bench * 0.75)]
    pc = dp.dropna(subset=["respivra_writer_pctile_2024"]).groupby("respivra_writer_pctile_2024").respivra_trx_2024.sum()
    cum = pc.sort_index().cumsum() / pc.sum()
    pct80 = int(cum[cum >= 0.8].index.min()) / 100
    targets = al[al.target_tier != "Non-target"]
    tcalls = calls[calls.target_tier != "Non-target"]

    rows = []

    def add(page, measure, value, fmt, context="National, no slicers"):
        rows.append(dict(page=page, measure=measure, context=context, expected=value, format=fmt))

    sh = {y: yr_r[y] / yr[y] for y in yr.index}
    add("1 Executive Summary", "Respivra TRx (Plan Year)", int(yr_r[2024]), "#,##0")
    add("1 Executive Summary", "Respivra TRx YoY %", yr_r[2024] / yr_r[2023] - 1, "0.0%", "Dim_Date[year] = 2024")
    add("1 Executive Summary", "Market TRx", int(yr[2024]), "#,##0", "Dim_Date[year] = 2024")
    add("1 Executive Summary", "Respivra Share %", sh[2024], "0.0%", "Dim_Date[year] = 2024")
    add("1 Executive Summary", "Share Change vs PY (pts)", (sh[2024] - sh[2023]) * 100, "+0.00", "Dim_Date[year] = 2024")
    add("1 Executive Summary", "Quota TRx", int(quota.quota_trx.sum()), "#,##0")
    add("1 Executive Summary", "Attainment %", yr_r[2024] / quota.quota_trx.sum(), "0.0%")
    for pid, plan in cfg.IC_PLANS.items():
        ctx = f"Plan = {plan['plan_name']}"
        d = fp[fp.plan_id == pid]
        add("1 Executive Summary / 5 Pay-for-Performance", "IC Payout $", round(d.payout_amount.sum(), 2), "$#,##0", ctx)
        add("1 Executive Summary / 5 Pay-for-Performance", "IC Budget $", cfg.IC_BUDGET_ANNUAL, "$#,##0", ctx)
        add("1 Executive Summary / 5 Pay-for-Performance", "IC Spend vs Budget %", d.payout_amount.sum() / cfg.IC_BUDGET_ANNUAL, "0.0%", ctx)
        el = d[d.eligible]
        add("1 Executive Summary / 5 Pay-for-Performance", "% Reps Earning",
            d.loc[d.payout_amount > 0, "rep_id"].nunique() / el.rep_id.nunique(), "0%", ctx)
        add("1 Executive Summary / 5 Pay-for-Performance", "IC Cost per Respivra TRx", d.payout_amount.sum() / yr_r[2024], "$0.00", ctx)
        add("5 Pay-for-Performance", "Over/Under Paid $", round(d.over_under_paid.sum(), 2), "+$#,##0", ctx)
        add("5 Pay-for-Performance", "Overpaid $", round(d.loc[d.over_under_paid > 0, "over_under_paid"].sum(), 2), "$#,##0", ctx)
        add("5 Pay-for-Performance", "Underpaid $", round(-d.loc[d.over_under_paid < 0, "over_under_paid"].sum(), 2), "$#,##0", ctx)
        add("5 Pay-for-Performance", "Misallocated Pay $", round(d.over_under_paid.abs().sum(), 2), "$#,##0", ctx)
        add("1 Executive Summary / 5 Pay-for-Performance", "% Rep-Quarters Below Threshold", float((el.comp1_payout_pct == 0).mean()), "0.0%", ctx)
        add("5 Pay-for-Performance", "Forfeited $", round(d.forfeited_amount.sum(), 2), "$#,##0", ctx)
        add("5 Pay-for-Performance", "Payout % of Target", d.payout_amount.sum() / d.target_prorated.sum(), "0.0%", ctx)
        for qn, v in el.groupby("quarter").comp2_payout_pct.mean().items():
            add("5 Pay-for-Performance", "Avg Comp 2 Payout %", v, "0%", f"{ctx}; quarter {qn}")
    add("2 Sales Performance", "% Territories at Goal", float((t_att >= 1).mean()), "0%")
    for r, v in att_reg.items():
        add("2 Sales Performance", "Attainment %", v, "0.0%", f"Region = {r}")
    add("3 Market & Competition", "Respivra Share % (CMS Annual)", None, "0.0%", "see 2022–2024 rows below")
    for y in (2022, 2023, 2024):
        a = ann[ann.year == y]
        add("3 Market & Competition", "Respivra Share % (CMS Annual)", a[a.product_id == our].trx.sum() / a.trx.sum(), "0.0%", f"Dim_Date[year] = {y}")
    rows = [r for r in rows if r["expected"] is not None]

    add("6 Plan Simulator", "Sim Payout $", round(sims["2024_CURRENT"].sim_amount.sum(), 2), "$#,##0", "All sliders at default")
    add("6 Plan Simulator", "Sim % Below Threshold", float((sims["2024_CURRENT"].sim_comp1 == 0).mean()), "0.0%", "All sliders at default")
    add("6 Plan Simulator", "Sim Median Payout %", float(sims["2024_CURRENT"].sim_pct.median()), "0.0%", "All sliders at default")
    add("6 Plan Simulator", "Sim Payout $", round(sims["2025_PROPOSED"].sim_amount.sum(), 2), "$#,##0", "Bookmark 'Simulator: proposed 2025'")
    add("6 Plan Simulator", "Sim % Below Threshold", float((sims["2025_PROPOSED"].sim_comp1 == 0).mean()), "0.0%", "Bookmark 'Simulator: proposed 2025'")
    add("6 Plan Simulator", "Sim Median Payout %", float(sims["2025_PROPOSED"].sim_pct.median()), "0.0%", "Bookmark 'Simulator: proposed 2025'")

    add("4 Rep Scorecard / 7 Targeting", "Calls", int(calls.calls.sum()), "#,##0")
    add("4 Rep Scorecard / 7 Targeting", "Calls per Rep-Month", calls.calls.sum() / len(calls[["rep_id", "month_start"]].drop_duplicates()), "0.0")
    add("4 Rep Scorecard / 7 Targeting", "Target Calls %", tcalls.calls.sum() / calls.calls.sum(), "0.0%")
    add("4 Rep Scorecard / 7 Targeting", "Target Reach %", tcalls.npi.nunique() / len(targets), "0.0%")
    add("7 Prescriber Targeting", "Benchmark Respivra Share 2024", bench, "0.0%")
    add("7 Prescriber Targeting", "High-Potential Low-Share Prescribers", int(len(hp)), "#,##0")
    add("7 Prescriber Targeting", "High-Potential Low-Share Opportunity TRx", int(hp.opportunity_trx_2024.sum()), "#,##0")
    add("7 Prescriber Targeting", "Opportunity TRx", int(dp.opportunity_trx_2024.sum()), "#,##0")
    add("7 Prescriber Targeting", "% Writers for 80% of Respivra TRx", pct80, "0%")

    OUT.mkdir(parents=True, exist_ok=True)
    ev = pd.DataFrame(rows)
    ev["expected"] = ev["expected"].astype(float).round(6)
    ev.to_csv(OUT / "expected_values.csv", index=False)
    rls = rls_expected(m, our, quota, fp)
    rls.to_csv(OUT / "expected_values_rls.csv", index=False)
    nat = rls[rls.role == "National"].iloc[0]
    sums_ok = all(abs(rls[rls.role == r][c].sum() - nat[c]) < 0.05
                  for r in ("Regional Director", "District Manager")
                  for c in ("territories_visible", "respivra_trx_2024", "ic_payout_2024_plan", "reps_visible"))
    checks.append(("rls_scopes_partition_national_totals", sums_ok,
                   f"{len(rls) - 1} scopes; regions and districts each add up to the national figures"))

    width = max(len(n) for n, *_ in checks)
    print("\nDAX reconciliation (Python emulation of the simulator measures)")
    for n, ok, msg in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {n:<{width}}  {msg}")
    print(f"\nWrote {len(ev)} expected values to {(OUT / 'expected_values.csv').relative_to(cfg.ROOT)}")
    (OUT / "reconciliation_log.json").write_text(json.dumps(
        [{"check": n, "pass": bool(ok), "detail": d} for n, ok, d in checks], indent=2) + "\n")
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
