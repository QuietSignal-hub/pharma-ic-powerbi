#!/usr/bin/env python3
"""
Phase 4 – Calculate incentive compensation payouts (the audit copy that DAX must reconcile to).

Inputs : data/synthetic/ (monthly Rx, alignment, quotas, quota basis, roster, assignments)
Outputs: data/synthetic/
    territory_quarter_performance.csv  territory x quarter: Respivra TRx, market TRx, share, quota, attainment
    fact_payout.csv                    plan x rep x quarter: every step of the calculation, audit-ready
    dim_pay_curve.csv                  attainment curve tiers per plan
    dim_share_grid.csv                 share-change grid bands per plan
    pay_curve_points.csv               attainment 0-200% -> payout %, per plan (for the curve visual)
    scenario_results.csv               one row per plan/scenario: cost, distribution, pay-for-performance
    payout_log.json                    validation checks and headline numbers

Plan logic (config.IC_PLANS, docs/assumptions.md §4):
  payout % = min(total_cap, w1 x curve(attainment) + w2 x grid(share change))
  payout $ = quarterly target ($8,750) x proration (days in seat / days in quarter) x payout %
  A rep who leaves before quarter end forfeits that quarter. New hires are prorated.
  "Fair" columns repeat the calculation against the formula quota (no deliberate mis-setting),
  so over/under-payment caused by quota setting is measurable.

Usage: python scripts/04_calc_payouts.py
"""
from __future__ import annotations

import copy
import json
import logging
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cfg  # noqa: E402

log = logging.getLogger("payouts")
S = cfg.DATA_SYNTHETIC
QTR_TARGET = cfg.TARGET_INCENTIVE_ANNUAL / 4


def round_money(x) -> np.ndarray:
    """Round to cents, half away from zero (payroll convention, and what DAX ROUND does).
    numpy's .round(2) rounds half to even, which differs on exact half-cent ties such as 1640.625."""
    from decimal import ROUND_HALF_UP, Decimal
    arr = np.asarray(x, dtype=float)
    return np.array([float(Decimal(repr(float(v))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) for v in arr.ravel()]).reshape(arr.shape)


# =========================================================================== #
# Plan mechanics
# =========================================================================== #
def curve_breakpoints(c: dict) -> tuple[np.ndarray, np.ndarray]:
    """(attainment, payout) vertices of the component-1 curve from the threshold up to the cap."""
    p_ae = 1 + (c["accel_end"] - 1) * c["accel_slope"]
    p_de = p_ae + (c["decel_end"] - c["accel_end"]) * c["decel_slope"]
    x = [c["threshold"], 1.0, c["accel_end"], c["decel_end"]]
    y = [c["threshold_payout"], 1.0, p_ae, p_de]
    if c["post_decel_slope"] > 0 and p_de < c["cap"]:
        x.append(c["decel_end"] + (c["cap"] - p_de) / c["post_decel_slope"])
        y.append(c["cap"])
    return np.array(x), np.minimum(np.array(y), c["cap"])


def curve_payout(att, c: dict) -> np.ndarray:
    """Component-1 payout % (piecewise formula, the form DAX SWITCH will use)."""
    att = np.asarray(att, dtype=float)
    t, tp = c["threshold"], c["threshold_payout"]
    p_ae = 1 + (c["accel_end"] - 1) * c["accel_slope"]
    p_de = p_ae + (c["decel_end"] - c["accel_end"]) * c["decel_slope"]
    below_target = tp + (att - t) * (1 - tp) / (1 - t) if t < 1 else np.ones_like(att)
    p = np.select(
        [att < t, att < 1.0, att < c["accel_end"], att < c["decel_end"]],
        [0.0, below_target, 1 + (att - 1) * c["accel_slope"], p_ae + (att - c["accel_end"]) * c["decel_slope"]],
        p_de + (att - c["decel_end"]) * c["post_decel_slope"],
    )
    return np.minimum(p, c["cap"])


def curve_payout_interp(att, c: dict) -> np.ndarray:
    """Independent implementation via interpolation over the vertices (cross-check only)."""
    att = np.asarray(att, dtype=float)
    x, y = curve_breakpoints(c)
    right = y[-1] if len(x) == 5 else y[-1] + (att - x[-1]) * c["post_decel_slope"]
    p = np.where(att < x[0], 0.0, np.where(att > x[-1], right, np.interp(att, x, y)))
    return np.minimum(p, c["cap"])


def grid_payout(delta, grid: list[tuple]) -> np.ndarray:
    delta = np.asarray(delta, dtype=float)
    return np.select([(delta >= lo) & (delta < hi) for lo, hi, _ in grid], [p for *_, p in grid], 0.0)


# =========================================================================== #
# Data preparation
# =========================================================================== #
def quarter_bounds(year: int, q: int) -> tuple[date, date]:
    start = date(year, 3 * q - 2, 1)
    end = date(year + (q == 4), (3 * q) % 12 + 1, 1) - timedelta(days=1)
    return start, end


def territory_quarters() -> pd.DataFrame:
    al = pd.read_parquet(S / "prescriber_alignment.parquet")[["npi", "territory_id"]]
    prod = pd.read_csv(cfg.DATA_PROCESSED / "dim_product.csv")
    our_id = int(prod.loc[prod["is_our_brand"], "product_id"].iloc[0])
    m = pd.concat([pd.read_parquet(S / f"fact_rx_monthly_{y}.parquet") for y in cfg.MONTHLY_YEARS])
    m = m.merge(al, on="npi")
    ms = pd.to_datetime(m["month_start"])
    m["year"], m["quarter"] = ms.dt.year, ms.dt.quarter
    m["respivra_trx"] = np.where(m["product_id"].eq(our_id), m["trx"], 0)
    tq = m.groupby(["territory_id", "year", "quarter"], as_index=False)[["respivra_trx", "trx"]].sum()
    tq = tq.rename(columns={"trx": "market_trx"})
    tq["share_pct"] = tq["respivra_trx"] / tq["market_trx"] * 100
    tq = tq.sort_values(["territory_id", "year", "quarter"])
    tq["share_prev_qtr_pct"] = tq.groupby("territory_id")["share_pct"].shift(1)
    tq["share_prev_year_pct"] = tq.groupby("territory_id")["share_pct"].shift(4)
    tq = tq[tq["year"].eq(cfg.PLAN_YEAR)].copy()
    tq["share_change_qoq_pts"] = tq["share_pct"] - tq["share_prev_qtr_pct"]
    tq["share_change_yoy_pts"] = tq["share_pct"] - tq["share_prev_year_pct"]

    quota = pd.read_csv(S / "fact_quota.csv")
    basis = pd.read_csv(S / "territory_quota_basis.csv").set_index("territory_id")
    phasing = json.loads((S / "synthetic_log.json").read_text())["quarter_phasing"]
    tq = tq.merge(quota[["territory_id", "year", "quarter", "quota_trx"]], on=["territory_id", "year", "quarter"])
    tq["fair_quota_trx"] = tq["territory_id"].map(basis["quota_formula"]) * tq["quarter"].map(
        lambda q: phasing[q - 1])
    tq["attainment"] = tq["respivra_trx"] / tq["quota_trx"]
    tq["fair_attainment"] = tq["respivra_trx"] / tq["fair_quota_trx"]
    return tq.reset_index(drop=True)


def rep_quarters() -> pd.DataFrame:
    a = pd.read_csv(S / "rep_territory_assignment.csv", parse_dates=["start_date", "end_date"])
    rows = []
    for q in range(1, 5):
        qs, qe = quarter_bounds(cfg.PLAN_YEAR, q)
        days_q = (qe - qs).days + 1
        for r in a.itertuples():
            start = r.start_date.date()
            end = r.end_date.date() if pd.notna(r.end_date) else date(9999, 12, 31)
            d = (min(end, qe) - max(start, qs)).days + 1
            if d > 0:
                rows.append(dict(rep_id=r.rep_id, territory_id=r.territory_id, year=cfg.PLAN_YEAR, quarter=q,
                                 quarter_start=qs, days_in_quarter=days_q, days_in_seat=d,
                                 left_before_quarter_end=end < qe))
    rq = pd.DataFrame(rows)
    rq["proration"] = rq["days_in_seat"] / rq["days_in_quarter"]
    return rq


# =========================================================================== #
# Payout calculation
# =========================================================================== #
def calculate(plan_id: str, plan: dict, rq: pd.DataFrame, tq: pd.DataFrame) -> pd.DataFrame:
    w, c = plan["weights"], plan["curve"]
    df = rq.merge(tq, on=["territory_id", "year", "quarter"], how="left")
    metric = "share_change_qoq_pts" if plan["share_metric"] == "qoq" else "share_change_yoy_pts"
    df["share_metric"] = plan["share_metric"]
    df["share_change_pts"] = df[metric]

    def total_pct(att):
        comp1 = curve_payout(att, c)
        comp2 = grid_payout(df["share_change_pts"], plan["share_grid"])
        weighted = w["attainment"] * comp1 + w["share"] * comp2
        return comp1, comp2, weighted, np.minimum(weighted, plan["total_cap"])

    df["comp1_payout_pct"], df["comp2_payout_pct"], df["weighted_payout_pct"], df["total_payout_pct"] = \
        total_pct(df["attainment"])
    df["target_incentive_qtr"] = QTR_TARGET
    df["target_prorated"] = round_money(QTR_TARGET * df["proration"])
    df["payout_earned"] = round_money(df["target_prorated"] * df["total_payout_pct"])
    forfeit = df["left_before_quarter_end"] & cfg.IC_RULES["leaver_forfeits_exit_quarter"]
    df["eligible"] = ~forfeit
    df["payout_amount"] = np.where(forfeit, 0.0, df["payout_earned"])
    df["forfeited_amount"] = np.where(forfeit, df["payout_earned"], 0.0)

    # Same plan against the formula quota: isolates the effect of quota setting
    *_, fair_total = total_pct(df["fair_attainment"])
    df["fair_total_payout_pct"] = fair_total
    df["fair_payout_amount"] = np.where(forfeit, 0.0, round_money(df["target_prorated"] * fair_total))
    df["over_under_paid"] = round_money(df["payout_amount"] - df["fair_payout_amount"])

    df["total_cap"] = plan["total_cap"]
    df.insert(0, "plan_id", plan_id)
    df.insert(1, "plan_name", plan["plan_name"])
    return df


def summarize(df: pd.DataFrame, plan_id: str, resp_total: float) -> dict:
    """resp_total = all plan-year Respivra TRx, vacant territory-quarters included (vacant seats still sell)."""
    el = df[df["eligible"]]
    rep = df.groupby("rep_id").agg(payout=("payout_amount", "sum"), target=("target_prorated", "sum"))
    full = df.groupby("rep_id")["proration"].sum().ge(3.99)  # in seat all year
    ann = (df[df["rep_id"].isin(full[full].index)]
           .groupby("rep_id").agg(resp=("respivra_trx", "sum"), quota=("quota_trx", "sum"),
                                  payout=("payout_amount", "sum")))
    ann["att"] = ann["resp"] / ann["quota"]
    top, bot = ann["att"].quantile(0.75), ann["att"].quantile(0.25)
    spend = float(df["payout_amount"].sum())
    by_q = el.groupby("quarter")["comp2_payout_pct"].mean()
    return {
        "plan_id": plan_id,
        "plan_name": df["plan_name"].iat[0],
        "ic_spend": round(spend, 2),
        "ic_budget": cfg.IC_BUDGET_ANNUAL,
        "spend_vs_budget": round(spend / cfg.IC_BUDGET_ANNUAL, 4),
        "spend_vs_target_pool": round(spend / el["target_prorated"].sum(), 4),
        "ic_cost_per_respivra_trx": round(spend / resp_total, 4),
        "rep_quarters_eligible": int(len(el)),
        "pct_rep_quarters_paid": round(float((el["payout_amount"] > 0).mean()), 4),
        "pct_rep_quarters_below_threshold": round(float((el["comp1_payout_pct"] == 0).mean()), 4),
        "pct_rep_quarters_at_cap": round(float((el["weighted_payout_pct"] >= el["total_cap"] - 1e-9).mean()), 4),
        "payout_pct_p10": round(float(el["total_payout_pct"].quantile(0.10)), 4),
        "payout_pct_median": round(float(el["total_payout_pct"].median()), 4),
        "payout_pct_p90": round(float(el["total_payout_pct"].quantile(0.90)), 4),
        "corr_attainment_payout": round(float(el["attainment"].corr(el["total_payout_pct"])), 4),
        "comp2_avg_q1_to_q4": [round(float(by_q.get(q, np.nan)), 3) for q in range(1, 5)],
        "top_vs_bottom_quartile_pay_ratio": round(float(ann.loc[ann["att"] >= top, "payout"].mean()
                                                        / ann.loc[ann["att"] <= bot, "payout"].mean()), 3),
        "overpaid_from_quota_setting": round(float(df.loc[df["over_under_paid"] > 0, "over_under_paid"].sum()), 2),
        "underpaid_from_quota_setting": round(float(df.loc[df["over_under_paid"] < 0, "over_under_paid"].sum()), 2),
        "forfeited": round(float(df["forfeited_amount"].sum()), 2),
    }


# =========================================================================== #
# Reference tables
# =========================================================================== #
def curve_tables(plans: dict) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    tiers, grids, points = [], [], []
    att = np.round(np.arange(0, 2.0001, 0.005), 3)
    for pid, p in plans.items():
        c = p["curve"]
        x, y = curve_breakpoints(c)
        names = ["Below threshold", "Threshold to target", "Accelerator", "Decelerator", "Post-decelerator", "Capped"]
        slopes = [0, (1 - c["threshold_payout"]) / (1 - c["threshold"]) if c["threshold"] < 1 else 0,
                  c["accel_slope"], c["decel_slope"], c["post_decel_slope"], 0]
        edges = [0.0, *x, cfg.INF]
        starts = [0.0, *y]
        for i, name in enumerate(names[: len(edges) - 1]):
            tiers.append(dict(plan_id=pid, tier_order=i + 1, tier_name=name, attainment_from=edges[i],
                              attainment_to=edges[i + 1], payout_at_from=starts[i] if i else 0.0,
                              slope=slopes[i] if i < len(slopes) else 0, cap=c["cap"]))
        for i, (lo, hi, pay) in enumerate(p["share_grid"]):
            grids.append(dict(plan_id=pid, band_order=i + 1, share_metric=p["share_metric"],
                              share_change_from_pts=lo, share_change_to_pts=hi, payout_pct=pay))
        points.append(pd.DataFrame({"plan_id": pid, "attainment": att, "payout_pct": curve_payout(att, c).round(4)}))
    t = pd.DataFrame(tiers).replace([np.inf, -np.inf], [999, -999])
    g = pd.DataFrame(grids).replace([np.inf, -np.inf], [999, -999])
    return t, g, pd.concat(points, ignore_index=True)


# =========================================================================== #
# Main
# =========================================================================== #
def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    tq = territory_quarters()
    rq = rep_quarters()
    plans = {**cfg.IC_PLANS}
    scenarios = getattr(cfg, "IC_SCENARIOS", {})
    for sid, s in scenarios.items():  # scenarios = overrides on top of the current plan
        p = copy.deepcopy(cfg.IC_PLANS["2024_CURRENT"])
        for k, v in s.items():
            p[k] = {**p[k], **v} if isinstance(v, dict) and k in ("curve", "weights") else v
        plans[sid] = p

    results = {pid: calculate(pid, p, rq, tq) for pid, p in plans.items()}
    resp_total = float(tq["respivra_trx"].sum())
    summary = pd.DataFrame([summarize(df, pid, resp_total) for pid, df in results.items()])
    summary.insert(1, "type", ["Plan" if pid in cfg.IC_PLANS else "Scenario" for pid in summary["plan_id"]])
    cur = results["2024_CURRENT"]

    # ======================= Validation =================================== #
    c = cfg.IC_PLANS["2024_CURRENT"]["curve"]
    probe = np.round(np.arange(0, 2.5, 0.0005), 4)
    spot = {0.74: 0.0, 0.75: 0.5, 0.875: 0.75, 1.0: 1.0, 1.1: 1.2, 1.25: 1.5, 1.4: 1.65, 1.5: 1.75, 1.75: 2.0, 2.2: 2.0}
    gspot = {-0.01: 0.0, 0.0: 0.5, 0.49: 0.5, 0.5: 0.75, 1.0: 1.0, 1.49: 1.0, 1.5: 1.25, 2.99: 1.5, 3.0: 2.0}
    grid = cfg.IC_PLANS["2024_CURRENT"]["share_grid"]
    seat = cur.groupby(["territory_id", "quarter"])["proration"].sum()
    checks = {
        "curve_two_implementations_agree": bool(np.allclose(curve_payout(probe, c), curve_payout_interp(probe, c))),
        "curve_spot_values": all(abs(float(curve_payout(k, c)) - v) < 1e-9 for k, v in spot.items()),
        "share_grid_boundaries": all(abs(float(grid_payout(k, grid)) - v) < 1e-9 for k, v in gspot.items()),
        "no_missing_inputs": bool(cur[["attainment", "share_change_pts", "quota_trx"]].notna().all().all()),
        "payout_pct_within_0_and_cap": bool(cur["total_payout_pct"].between(0, c["cap"]).all()),
        "proration_per_territory_quarter_le_1": bool((seat <= 1 + 1e-9).all()),
        "forfeits_only_for_leavers": bool((cur.loc[cur["forfeited_amount"] > 0, "left_before_quarter_end"]).all()),
        "payout_recomputes": bool(np.allclose(
            cur["payout_amount"], np.where(cur["eligible"], (QTR_TARGET * cur["proration"]).round(2)
                                           * cur["total_payout_pct"], 0), atol=0.01)),
        "target_pool_within_budget": float(cur["target_prorated"].sum()) <= cfg.IC_BUDGET_ANNUAL + 0.01,
        "rows_cover_all_seats": int(cur.groupby("quarter")["territory_id"].nunique().min()) >= cfg.N_TERRITORIES - cfg.N_VACANCIES,
    }
    passed = all(checks.values())

    # ======================= Write ========================================= #
    tq_out = tq.copy()
    for col in ["share_pct", "share_prev_qtr_pct", "share_prev_year_pct", "share_change_qoq_pts",
                "share_change_yoy_pts", "fair_quota_trx", "attainment", "fair_attainment"]:
        tq_out[col] = tq_out[col].round(6)
    tq_out.to_csv(S / "territory_quarter_performance.csv", index=False)
    payout = pd.concat([results[pid] for pid in cfg.IC_PLANS], ignore_index=True)  # plans only
    keep = ["plan_id", "plan_name", "rep_id", "territory_id", "year", "quarter", "quarter_start",
            "days_in_quarter", "days_in_seat", "proration", "left_before_quarter_end", "eligible",
            "quota_trx", "respivra_trx", "attainment", "comp1_payout_pct",
            "share_metric", "share_change_pts", "comp2_payout_pct", "weighted_payout_pct", "total_payout_pct",
            "target_incentive_qtr", "target_prorated", "payout_earned", "payout_amount", "forfeited_amount",
            "fair_quota_trx", "fair_attainment", "fair_total_payout_pct", "fair_payout_amount", "over_under_paid"]
    payout = payout[keep]
    for col in ["proration", "attainment", "comp1_payout_pct", "share_change_pts", "comp2_payout_pct",
                "weighted_payout_pct", "total_payout_pct", "fair_quota_trx", "fair_attainment", "fair_total_payout_pct"]:
        payout[col] = payout[col].round(6)
    payout.to_csv(S / "fact_payout.csv", index=False)
    tiers, grids, points = curve_tables(cfg.IC_PLANS)
    tiers.to_csv(S / "dim_pay_curve.csv", index=False)
    grids.to_csv(S / "dim_share_grid.csv", index=False)
    points.to_csv(S / "pay_curve_points.csv", index=False)
    summary.to_csv(S / "scenario_results.csv", index=False)

    plog = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "passed": passed, "checks": checks, "rules": cfg.IC_RULES,
        "plans": list(plans), "summary": summary.to_dict(orient="records"),
        "rows": {"fact_payout.csv": int(len(payout)), "territory_quarter_performance.csv": int(len(tq_out))},
    }
    (S / "payout_log.json").write_text(json.dumps(plog, indent=2, default=str) + "\n")

    # ======================= Report ======================================== #
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    show = summary.set_index("plan_id").drop(columns=["plan_name", "ic_budget", "type"]).T
    print("\n=== Plan results (2024 data) ===")
    print(show.to_string())
    print("\n=== Checks ===")
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
