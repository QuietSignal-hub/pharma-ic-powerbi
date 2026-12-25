# Pharma Sales Incentive Compensation Analytics (Power BI)

> **Year-end review of a pharma sales force's 2024 incentive compensation (IC) plan, and a data-driven redesign for 2025.**
> Built on 1.35M rows of real CMS Medicare Part D prescribing data, with a seeded synthetic sales force, a Python payout
> engine and a Power BI semantic model built to reconcile to that engine to the cent (verified today by a Python replay
> of the DAX logic; the in-Desktop QA check runs once the report is built).

![2024 at a glance](docs/images/kpi_strip.png)

📄 **[One-page memo to the VP of Sales (PDF)](docs/insights_memo.pdf)** · [Markdown version](docs/insights_memo.md) ·
[Assumptions](docs/assumptions.md) · [Power BI setup](powerbi/README.md)

**Status:** data pipeline, payout engine, Power BI semantic model (119 DAX measures, RLS) and the memo are complete. The
report pages are being built in Power BI Desktop; the charts below are Python renders of the same numbers the report
shows, and Desktop screenshots plus a live link will be added when the report is published.

---

## The business problem

Aerovant Pharma (fictional) sells **Respivra**, a once-daily triple-therapy COPD inhaler, through 120 sales territories.
Before designing the 2025 IC plan, the VP of Sales and the IC team asked three questions:

1. **Performance:** which regions, districts and reps underperform, and why?
2. **Pay-for-performance:** did payouts track results, and were quotas fair?
3. **Scenario:** how would changes to the threshold, accelerator, cap and component weights change IC cost and who gets paid?

## The answer in one minute

| Finding | Evidence |
|---|---|
| **Growth beat a soft quota.** Respivra grew 26% while the quota assumed 22%, so national attainment was 103%. | Every district landed between 97% and 109% of quota. |
| **The plan paid everyone.** No territory finished the year below the 75% threshold, so 100% of rep-quarters were paid. | Top-quartile reps earned only **1.41×** the bottom quartile. |
| **The share component paid by the calendar, not by effort.** As the brand matured, quarterly share gains shrank, and so did the payout. | Average share-component payout fell **116% → 80% → 61% → 37%** from Q1 to Q4. |
| **Bad quotas moved $91K of pay to the wrong people.** Eight quotas were set far from the formula. | One rep grew share 5.9 points and was still paid 28% less than a fair quota would have paid. |

**Recommendation for 2025:** raise the threshold to 90%, steepen the accelerator to 3× between 100% and 120%, move the weights
to 85/15 with a share grid recalibrated for a maturing brand, and **lock quotas to the formula** with committee sign-off for
any override. On 2024 results this spends 102.8% of budget and raises pay differentiation from 1.41× to **2.07×**. The quota
governance is not optional: the steeper curve doubles the cost of a bad quota (from $91K to $186K of misallocated pay).

---

## 1. Performance: where Respivra won and missed

![Respivra share and market segments](docs/images/market_share.png)

Respivra took about 8 share points in two years, mostly from branded ICS/LABA inhalers as Symbicort and Advair Diskus
switched to generics. Breztri, the only other triple, is growing quickly from a small base.

![Attainment by district](docs/images/attainment_by_district.png)

The South (Tennessee & Deep South, South Central) beat quota with the highest share; the West and the Northeast metros missed.

## 2. Pay-for-performance: did pay track results?

![Attainment vs payout under both plans](docs/images/pay_for_performance.png)

Under the 2024 plan, payouts cluster tightly around 100% whatever the attainment. The eight planted mis-set quotas sit at the
extremes: reps with inflated quotas (orange) are underpaid, reps with soft quotas (green) are overpaid. The proposed plan
spreads pay much more steeply with performance, which is also why quota errors become more expensive under it.

![Plan design: payout curve and share component](docs/images/plan_design.png)

## 3. Scenarios: what each lever does

![Scenario comparison](docs/images/scenarios.png)

A lower cap changes nothing (no rep came near 200%). A 90% threshold on its own cuts spend to 91% of budget and lifts
differentiation to 1.89×, but keeps the flat accelerator and the calendar-driven share grid; only the combined redesign
separates top from bottom performers by more than 2×. The Power BI **Plan
Simulator** page recalculates all 476 rep-quarters live from what-if sliders.

## 4. Targeting: where the next share points are

![Pareto and opportunity by district](docs/images/targeting.png)

39% of Respivra writers produce 80% of its TRx. The largest untapped volume (TRx at national share) sits in the lowest-share
districts, and 410 of the 542 high-potential, low-share prescribers are already Tier A call targets, so the gap is call
quality and message, not coverage.

---

## How it is built

```mermaid
flowchart LR
    A[CMS Part D API<br/>2022–2024, 1.35M rows] --> B[01 Extract<br/>01b ZIP + RUCA]
    B --> C[02 Clean<br/>basket, specialties,<br/>deciles]
    C --> D[03 Synthetic layer<br/>territories, roster,<br/>quotas, calls, monthly split]
    D --> E[04 Payout engine<br/>2 plans, 6 scenarios]
    E --> F[05 Build model<br/>PBIP / TMDL + 119 DAX measures]
    F --> G[05b Reconcile<br/>DAX logic replayed in Python]
    G --> H[Power BI report<br/>8 pages, RLS]
```

**Star schema** (all relationships many-to-one, single direction):

```mermaid
flowchart TB
    DD[Dim_Date] --- FR[Fact_Rx<br/>month × prescriber × product]
    DPR[Dim_Product] --- FR
    FR --- DPS[Dim_Prescriber]
    DPS --- DT[Dim_Territory<br/>region › district › territory]
    DT --- FQ[Fact_Quota]
    DT --- FP[Fact_Payout<br/>plan × rep × quarter]
    DR[Dim_Rep] --- FP
    DR --- FC[Fact_Calls]
    DPS --- FC
    DT --- FCV[Fact_Coverage]
```

**Power BI features:** semantic model stored as **PBIP/TMDL** text and generated from a single `measures.dax` source with
13 automated validation checks · 119 measures (YTD/QTD/PY, rolling 3 months, RANKX, Pareto, `SWITCH`-based payout curve) ·
what-if parameters driving a live **plan simulator** · field parameters · drill-through scorecard with custom tooltip ·
plan bookmarks (current vs proposed) · **dynamic RLS** (`USERPRINCIPALNAME()`; National, Regional Director, District
Manager) · a hidden QA page with reconciliation measures that compare the DAX with the Python audit copy (to be
confirmed in Desktop; a Python replay of the same logic already matches to the cent).

## Data: what is real and what is synthetic

| Real (CMS Medicare Part D, public) | Synthetic (seed 20241231, every rule in [assumptions.md](docs/assumptions.md)) |
|---|---|
| Prescriptions by prescriber and product, 2022–2024 | Monthly split (Denton smoothing per territory, winter seasonality) |
| 18-product respiratory maintenance basket | 4 regions, 12 districts, 120 ZIP-based territories |
| Prescriber specialty, location, ZIP, urban/rural code | 125 fictional reps, 6 vacancies, quarterly quotas |
| 206,166 prescribers after filtering (96.8% of TRx kept) | 124K call records; IC payouts for two plans |

Respivra and Aerovant Pharma are fictional; a real triple-therapy inhaler's CMS data is used as a proxy and renamed
everywhere. CMS suppresses rows with fewer than 11 claims and covers Medicare Part D only; see
[assumptions.md](docs/assumptions.md) for all limitations and [data_dictionary.md](docs/data_dictionary.md) for every column.

## Repository

```
├── scripts/          01–05b pipeline, 06 README figures, 07 memo PDF, config.py (every constant)
├── data/
│   ├── processed/    cleaned CMS tables (Parquet + CSV)
│   └── synthetic/    territories, roster, quotas, calls, monthly Rx, payouts, scenarios
├── powerbi/
│   ├── AerovantIC.pbip + .SemanticModel/ (TMDL) + .Report/
│   ├── dax/measures.dax      source of truth for all measures
│   ├── theme/theme.json      validated, colorblind-safe palette
│   ├── report_spec.md        page-by-page build spec
│   ├── publish_guide.md      RLS testing and publishing
│   └── qa/                   expected values for every page
└── docs/             insights memo (MD + PDF), assumptions, data dictionary, figures
```

## Reproduce

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/01_extract_cms.py           # ~20 min, ~1.35M rows from the CMS API
.venv/bin/python scripts/01b_extract_provider_geo.py # ~8 min, prescriber ZIP + urban/rural codes
.venv/bin/python scripts/02_clean_cms.py             # ~10 s, filters + model-ready tables
.venv/bin/python scripts/03_generate_synthetic.py    # ~6 s, territories, reps, quotas, calls (seeded)
.venv/bin/python scripts/04_calc_payouts.py          # ~3 s, payouts for both plans + scenarios
.venv/bin/python scripts/05_build_model.py           # ~3 s, validates + writes the Power BI model
.venv/bin/python scripts/05b_expected_values.py      # ~2 s, Python replay of the DAX + expected values
.venv/bin/python scripts/06_readme_figures.py        # ~5 s, the charts in this README
.venv/bin/python scripts/07_memo_pdf.py              # ~1 s, docs/insights_memo.md -> one-page PDF
```

The processed and synthetic data are committed, so steps 01–02 are only needed to rebuild from the CMS source. To open the
model in Power BI Desktop (Windows), see [powerbi/README.md](powerbi/README.md).
