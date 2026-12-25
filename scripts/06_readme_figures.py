"""
Phase 7 (preview): static figures for the GitHub README.

Renders PNGs into docs/images/ straight from the processed and synthetic data, using the
report theme's palette (Respivra = blue slot 1, competitor segments in fixed order). These are
Python renders of the same numbers the Power BI report shows, not Desktop screenshots; those
are added once the report pages are built.

Run from repo root:  .venv/bin/python scripts/06_readme_figures.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cfg  # noqa: E402

S, P = cfg.DATA_SYNTHETIC, cfg.DATA_PROCESSED
OUT = cfg.ROOT / "docs" / "images"

BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK2, GRID, AXIS, GRAY, MID = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#b3b3b3", "#efefef"
SEG_COLORS = {"Respivra": BLUE, "Triple competitor": ORANGE, "LAMA/LABA competitor": AQUA, "ICS/LABA competitor": YELLOW}

plt.rcParams.update({
    "font.family": ["Arial", "Helvetica", "DejaVu Sans"], "font.size": 10, "text.color": INK,
    "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "axes.titlesize": 12, "axes.titleweight": "bold",
    "axes.titlelocation": "left", "axes.titlepad": 10, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 0.8, "xtick.color": INK2, "ytick.color": INK2,
    "xtick.major.size": 0, "ytick.major.size": 0, "legend.frameon": False, "figure.dpi": 100,
    "savefig.dpi": 200, "savefig.bbox": "tight", "savefig.facecolor": "white", "savefig.pad_inches": 0.25,
})


def ref_line(ax, value, axis="y", label=None):
    kw = dict(color=INK2, linewidth=1.2, linestyle=(0, (6, 4)), zorder=1)
    (ax.axhline if axis == "y" else ax.axvline)(value, **kw)
    if label:
        if axis == "y":
            ax.text(ax.get_xlim()[1], value, f" {label}", va="center", ha="left", color=INK2, fontsize=9)
        else:
            ax.text(value, ax.get_ylim()[1], label, va="bottom", ha="center", color=INK2, fontsize=9)


def pct(x, d=0):
    return f"{x * 100:.{d}f}%"


# --------------------------------------------------------------------------- #
def load():
    prod = pd.read_csv(P / "dim_product.csv")
    our = int(prod.loc[prod.is_our_brand, "product_id"].iloc[0])
    al = pd.read_parquet(S / "prescriber_alignment.parquet")[["npi", "territory_id"]]
    ter = pd.read_csv(S / "dim_territory.csv").set_index("territory_id")
    m = pd.concat([pd.read_parquet(S / f"fact_rx_monthly_{y}.parquet") for y in (2023, 2024)])
    m["month_start"] = pd.to_datetime(m["month_start"])
    m["resp"] = np.where(m.product_id.eq(our), m.trx, 0)
    m["seg"] = m.product_id.map(prod.set_index("product_id").competitive_segment)
    m = m.merge(al, on="npi")
    return dict(prod=prod, our=our, ter=ter, m=m,
                quota=pd.read_csv(S / "fact_quota.csv"), fp=pd.read_csv(S / "fact_payout.csv"),
                qb=pd.read_csv(S / "territory_quota_basis.csv").set_index("territory_id"),
                points=pd.read_csv(S / "pay_curve_points.csv"), sr=pd.read_csv(S / "scenario_results.csv").set_index("plan_id"),
                dp=pd.read_parquet(P / "dim_prescriber.parquet"), ak=json.loads((S / "_answer_key.json").read_text()))


def kpi_strip(d) -> dict:
    m, q, fp = d["m"], d["quota"], d["fp"]
    yr = m.groupby(m.month_start.dt.year)[["resp", "trx"]].sum()
    c = fp[fp.plan_id == "2024_CURRENT"]
    k = {
        "resp24": yr.loc[2024, "resp"], "yoy": yr.loc[2024, "resp"] / yr.loc[2023, "resp"] - 1,
        "share24": yr.loc[2024, "resp"] / yr.loc[2024, "trx"],
        "dshare": (yr.loc[2024, "resp"] / yr.loc[2024, "trx"] - yr.loc[2023, "resp"] / yr.loc[2023, "trx"]) * 100,
        "att": yr.loc[2024, "resp"] / q.quota_trx.sum(), "spend": c.payout_amount.sum(),
        "budget": cfg.IC_BUDGET_ANNUAL, "paid": (c[c.eligible].payout_amount > 0).mean(),
        "moved": c.over_under_paid.abs().sum(),
    }
    tiles = [
        ("Respivra TRx, 2024", f"{k['resp24'] / 1e6:.2f}M", f"+{k['yoy'] * 100:.1f}% vs 2023"),
        ("Respivra market share", pct(k["share24"], 1), f"+{k['dshare']:.1f} pts vs 2023"),
        ("Quota attainment", pct(k["att"], 1), "national, 2024"),
        ("IC spend", f"${k['spend'] / 1e6:.2f}M", f"{pct(k['spend'] / k['budget'], 1)} of $4.2M budget"),
        ("Rep-quarters paid", pct(k["paid"]), "75% threshold never binds"),
        ("Pay moved by bad quotas", f"${k['moved'] / 1e3:.0f}K", "8 of 120 territories"),
    ]
    fig, axes = plt.subplots(1, 6, figsize=(13, 1.7))
    for ax, (lab, val, sub) in zip(axes, tiles):
        ax.axis("off")
        ax.add_patch(plt.Rectangle((0, 0), 1, 1, transform=ax.transAxes, color="#f4f5f7", zorder=0))
        ax.text(0.08, 0.78, lab, transform=ax.transAxes, fontsize=9.5, color=INK2)
        ax.text(0.08, 0.40, val, transform=ax.transAxes, fontsize=21, fontweight="bold", color=INK)
        ax.text(0.08, 0.13, sub, transform=ax.transAxes, fontsize=8.5, color=INK2)
    fig.subplots_adjust(wspace=0.08)
    fig.savefig(OUT / "kpi_strip.png")
    plt.close(fig)
    return k


def market(d):
    m = d["m"]
    mo = m.groupby("month_start")[["resp", "trx"]].sum()
    share = mo.resp / mo.trx * 100
    m["q"] = m.month_start.dt.year.astype(str).str[2:] + " Q" + m.month_start.dt.quarter.astype(str)
    seg = m.groupby(["q", "seg"]).trx.sum().unstack()
    seg = seg.div(seg.sum(axis=1), axis=0) * 100

    fig, (a, b) = plt.subplots(1, 2, figsize=(13, 4.2), gridspec_kw={"width_ratios": [1.15, 1]})
    a.plot(share.index, share.values, color=BLUE, linewidth=2.2)
    a.scatter([share.index[-1]], [share.values[-1]], color=BLUE, s=40, zorder=3, edgecolor="white", linewidth=1.5)
    a.annotate(f"{share.values[-1]:.1f}%", (share.index[-1], share.values[-1]), xytext=(6, 0),
               textcoords="offset points", va="center", fontsize=10, fontweight="bold")
    a.annotate(f"{share.values[0]:.1f}%", (share.index[0], share.values[0]), xytext=(0, -14),
               textcoords="offset points", ha="left", fontsize=9, color=INK2)
    a.set_ylim(25, 38)
    a.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    a.grid(axis="x", visible=False)
    a.set_title("Respivra share of the respiratory maintenance market, by month")
    import matplotlib.dates as mdates
    a.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 4, 7, 10]))
    a.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))

    order = ["Respivra", "Triple competitor", "LAMA/LABA competitor", "ICS/LABA competitor"]
    bottom = np.zeros(len(seg))
    x = np.arange(len(seg))
    for s in order:
        v = seg[s].values
        b.bar(x, v, bottom=bottom, color=SEG_COLORS[s], width=0.72, edgecolor="white", linewidth=1.5, label=s)
        if s in ("Respivra", "ICS/LABA competitor"):
            for xi, (bt, vi) in enumerate(zip(bottom, v)):
                b.text(xi, bt + vi / 2, f"{vi:.0f}%", ha="center", va="center", fontsize=8.5,
                       color="white" if s == "Respivra" else "#412402")
        bottom += v
    b.set_xticks(x, seg.index)
    b.set_ylim(0, 100)
    b.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    b.grid(axis="x", visible=False)
    b.set_title("Share of market TRx by competitive segment, by quarter")
    b.legend(ncol=4, loc="upper left", bbox_to_anchor=(0, -0.09), fontsize=8.5, handlelength=1, columnspacing=1)
    fig.tight_layout(w_pad=3)
    fig.savefig(OUT / "market_share.png")
    plt.close(fig)


def attainment(d):
    m, q, ter = d["m"], d["quota"], d["ter"]
    m24 = m[m.month_start.dt.year == 2024]
    dist = ter.district_name
    a = m24.groupby(m24.territory_id.map(dist)).resp.sum() / q.groupby(q.territory_id.map(dist)).quota_trx.sum() * 100
    a = a.sort_values()
    fig, ax = plt.subplots(figsize=(8.5, 4.8))
    cols = [BLUE if v >= 100 else GRAY for v in a.values]
    ax.barh(a.index, a.values - 90, left=90, color=cols, height=0.62)
    for i, v in enumerate(a.values):
        ax.text(v + 0.25, i, f"{v:.1f}%", va="center", fontsize=9)
    ax.set_xlim(90, 112)
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(2))
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.grid(axis="y", visible=False)
    ref_line(ax, 100, axis="x", label="quota")
    ax.set_title("2024 quota attainment by district", pad=18)
    fig.savefig(OUT / "attainment_by_district.png")
    plt.close(fig)


def pay_for_performance(d) -> dict:
    fp, qb = d["fp"], d["qb"]
    planted = {x["territory_id"] for x in d["ak"]["misset_quotas"]}
    out = {}
    fig, axes = plt.subplots(1, 2, figsize=(13, 5), sharey=True)
    for ax, (pid, title) in zip(axes, [("2024_CURRENT", "2024 Current Plan"), ("2025_PROPOSED", "Proposed 2025 Plan")]):
        g = (fp[fp.plan_id == pid].groupby("rep_id")
             .agg(trx=("respivra_trx", "sum"), q=("quota_trx", "sum"), pay=("payout_amount", "sum"),
                  tgt=("target_prorated", "sum"), terr=("territory_id", "first")))
        g = g[g.pay > 0]
        g["att"], g["pp"] = g.trx / g.q * 100, g.pay / g.tgt * 100
        g["qs"] = g.terr.map(qb.quota_vs_formula).map(lambda v: "A" if v > 1.10 else ("B" if v < 0.90 else "I"))
        style = {"I": (BLUE, "o", 34, "Quota in line with formula"), "A": (ORANGE, "^", 70, "Quota set above formula"),
                 "B": (AQUA, "s", 56, "Quota set below formula")}
        for k, (c, mk, sz, lab) in style.items():
            s = g[g.qs == k]
            ax.scatter(s.att, s.pp, c=c, marker=mk, s=sz, edgecolor="white", linewidth=1.2, zorder=3, label=lab)
        ax.set_xlim(80, 140)
        ax.set_ylim(0, 175)
        ref_line(ax, 100, "x")
        ref_line(ax, 100, "y")
        ratio = d["sr"].loc[pid, "top_vs_bottom_quartile_pay_ratio"]
        out[pid] = ratio
        ax.set_title(f"{title}: top-quartile reps earn {ratio:.2f}× the bottom quartile")
        ax.set_xlabel("Attainment (Respivra TRx ÷ quota)")
        ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
        w = g[g.terr == "D01-T10"]
        if len(w):
            r = w.iloc[0]
            ax.annotate("Williamsville, NY: share up 5.9 pts,\nbut quota set 23% above formula",
                        (r.att, r.pp), xytext=(100, 28) if pid == "2024_CURRENT" else (102, 22),
                        fontsize=8.5, color=INK2, arrowprops=dict(arrowstyle="-", color=INK2, lw=0.8))
    axes[0].set_ylabel("Payout % of target incentive")
    handles = [Line2D([], [], marker=mk, color="none", markerfacecolor=c, markeredgecolor="white", markersize=8, label=lab)
               for c, mk, _, lab in [(BLUE, "o", 0, "Quota in line with formula"), (ORANGE, "^", 0, "Quota set above formula (planted)"),
                                     (AQUA, "s", 0, "Quota set below formula (planted)")]]
    fig.legend(handles=handles, ncol=3, loc="upper left", bbox_to_anchor=(0.06, 1.04), fontsize=9)
    fig.tight_layout(w_pad=3)
    fig.savefig(OUT / "pay_for_performance.png")
    plt.close(fig)
    return out


def plan_design(d):
    pts, fp = d["points"], d["fp"]
    fig, (a, b) = plt.subplots(1, 2, figsize=(13, 4.2))
    for pid, c, lab, ls in [("2024_CURRENT", GRAY, "2024 Current Plan", "-"), ("2025_PROPOSED", BLUE, "Proposed 2025 Plan", "-")]:
        p = pts[(pts.plan_id == pid) & (pts.attainment.between(0.6, 1.7))]
        a.plot(p.attainment * 100, p.payout_pct * 100, color=c, linewidth=2.4, linestyle=ls, label=lab)
    a.set_xlim(60, 170)
    a.set_ylim(0, 215)
    a.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    a.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    a.set_xlabel("Attainment")
    a.grid(axis="x", visible=False)
    a.text(61, 18, "2024: threshold 75%,\n2× accelerator to 125%", fontsize=8.5, color=INK2)
    a.text(128, 100, "Proposed: threshold 90%,\n3× accelerator to 120%", fontsize=8.5, color=BLUE)
    a.set_title("TRx component payout curve (cap 200%)")
    a.legend(loc="upper left", fontsize=9)

    q = []
    for pid in ("2024_CURRENT", "2025_PROPOSED"):
        el = fp[(fp.plan_id == pid) & fp.eligible]
        q.append(el.groupby("quarter").comp2_payout_pct.mean().values * 100)
    x = np.arange(4)
    for i, (vals, c, lab) in enumerate([(q[0], GRAY, "2024 share grid"), (q[1], BLUE, "Mature-brand grid (proposed)")]):
        bars = b.bar(x + (i - 0.5) * 0.36, vals, width=0.34, color=c, label=lab, edgecolor="white", linewidth=1.2)
        for bx, v in zip(bars, vals):
            b.text(bx.get_x() + bx.get_width() / 2, v + 3, f"{v:.0f}%", ha="center", fontsize=8.5)
    b.set_xticks(x, ["Q1", "Q2", "Q3", "Q4"])
    b.set_ylim(0, 175)
    b.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    b.grid(axis="x", visible=False)
    ref_line(b, 100, "y", label="target")
    b.set_title("Share component average payout, by quarter")
    b.legend(loc="upper right", fontsize=9)
    fig.tight_layout(w_pad=3)
    fig.savefig(OUT / "plan_design.png")
    plt.close(fig)


def scenarios(d):
    sr = d["sr"]
    order = ["2024_CURRENT", "S6_CAP_175", "S1_THRESHOLD_85", "S2_THRESHOLD_90", "S3_ACCEL_3X",
             "S4_WEIGHTS_90_10", "S5_TRX_ONLY", "2025_PROPOSED"]
    lab = {"2024_CURRENT": "2024 Current Plan", "S6_CAP_175": "Cap 175%", "S1_THRESHOLD_85": "Threshold 85%",
           "S2_THRESHOLD_90": "Threshold 90%", "S3_ACCEL_3X": "Accelerator 3× to 120%",
           "S4_WEIGHTS_90_10": "Weights 90/10", "S5_TRX_ONLY": "100% TRx (no share)", "2025_PROPOSED": "Proposed 2025 Plan"}
    s = sr.loc[order]
    fig, (a, b) = plt.subplots(1, 2, figsize=(13, 4.2), sharey=True)
    y = np.arange(len(order))[::-1]
    cols = [GRAY if p == "2024_CURRENT" else (BLUE if p == "2025_PROPOSED" else "#85b7eb") for p in order]
    spend = s.ic_spend / s.ic_budget * 100
    a.barh(y, spend, color=cols, height=0.62)
    for yi, v, p in zip(y, spend, order):
        a.text(v - 1.5, yi, f"{v:.1f}%", va="center", ha="right", fontsize=9,
               color="white" if p == "2025_PROPOSED" else INK)
    a.set_yticks(y, [lab[p] for p in order])
    a.set_xlim(0, 120)
    a.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    a.grid(axis="y", visible=False)
    ref_line(a, 100, "x", label="budget")
    a.set_title("IC spend vs $4.2M budget", pad=16)
    b.barh(y, s.top_vs_bottom_quartile_pay_ratio, color=cols, height=0.62)
    for yi, v in zip(y, s.top_vs_bottom_quartile_pay_ratio):
        b.text(v + 0.03, yi, f"{v:.2f}×", va="center", fontsize=9)
    b.set_xlim(0, 2.5)
    b.grid(axis="y", visible=False)
    b.set_title("Pay differentiation: top ÷ bottom attainment quartile", pad=16)
    fig.tight_layout(w_pad=2)
    fig.savefig(OUT / "scenarios.png")
    plt.close(fig)


def targeting(d) -> dict:
    dp, ter = d["dp"], d["ter"]
    al = pd.read_parquet(S / "prescriber_alignment.parquet")[["npi", "territory_id"]]
    dp = dp.merge(al, on="npi")
    pc = dp.dropna(subset=["respivra_writer_pctile_2024"]).groupby("respivra_writer_pctile_2024").respivra_trx_2024.sum().sort_index()
    cum = pc.cumsum() / pc.sum() * 100
    p80 = int(cum[cum >= 80].index.min())
    od = dp.groupby(dp.territory_id.map(ter.district_name)).opportunity_trx_2024.sum().sort_values() / 1000
    fig, (a, b) = plt.subplots(1, 2, figsize=(13, 4.2))
    a.fill_between(cum.index, cum.values, color=BLUE, alpha=0.10, linewidth=0)
    a.plot(cum.index, cum.values, color=BLUE, linewidth=2.2)
    a.set_xlim(1, 100)
    a.set_ylim(0, 100)
    ref_line(a, 80, "y")
    a.scatter([p80], [cum.loc[p80]], color=BLUE, s=40, zorder=3, edgecolor="white", linewidth=1.5)
    a.annotate(f"top {p80}% of writers → 80% of Respivra TRx", (p80, cum.loc[p80]), xytext=(8, -18),
               textcoords="offset points", fontsize=9)
    a.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    a.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    a.set_xlabel("Respivra writers, ranked by 2024 Respivra TRx")
    a.grid(axis="x", visible=False)
    a.set_title("Pareto: cumulative share of Respivra TRx")
    b.barh(od.index, od.values, color=BLUE, height=0.62)
    for i, v in enumerate(od.values):
        b.text(v + 2, i, f"{v:.0f}K", va="center", fontsize=9)
    b.set_xlim(0, od.max() * 1.15)
    b.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}K")
    b.grid(axis="y", visible=False)
    b.set_title("Share opportunity (TRx at national share), by district")
    fig.tight_layout(w_pad=3)
    fig.savefig(OUT / "targeting.png")
    plt.close(fig)
    return {"p80": p80}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    d = load()
    k = kpi_strip(d)
    market(d)
    attainment(d)
    corr = pay_for_performance(d)
    plan_design(d)
    scenarios(d)
    t = targeting(d)
    files = sorted(p.name for p in OUT.glob("*.png"))
    print("Wrote", len(files), "figures to", OUT.relative_to(cfg.ROOT), ":", ", ".join(files))
    print({k2: (round(float(v), 4) if isinstance(v, (float, np.floating)) else int(v)) for k2, v in k.items()}, corr, t)
    return 0


if __name__ == "__main__":
    sys.exit(main())
