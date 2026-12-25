# Report build spec: Respivra 2024 IC Plan Review

How to build the eight report pages on top of the `AerovantIC` semantic model. Every
measure named here is in `powerbi/dax/measures.dax`, and in Desktop it sits in
`_Measures` under the same display folder. Build time is roughly 2–3 hours.

**Before you start:** apply the theme (View → Themes → Browse for themes →
`powerbi/theme/theme.json`), then check that the QA page in §11 shows
"✔ DAX reconciles to Python audit copy".

---

## 1. Global layout and style rules

| Item | Rule |
|---|---|
| Canvas | 16:9, 1280 × 720 (Format page → Canvas settings). Page background comes from the theme (#F9F9F9), visuals are white cards with a 1 px #E7E7E7 border. |
| Grid | 16 px outer margin, 12 px gutter. Header band y 16–60, slicer row y 68–108, content y 120–704. |
| Header | Text box at x 16, y 16, w 900: page title in Segoe UI Semibold 18 (#191919), then a subtitle line in Segoe UI 10 (#666666) giving scope and source, e.g. "National · Jan–Dec 2024 · CMS Part D prescriptions (real) · sales force, quotas, calls and payouts (synthetic)". |
| Viewer scope | A card with `[Viewer Scope]` at the right of the slicer row (x 980, y 68, w 284, h 40) on every page except Methodology, 10 pt #666666, no background. It shows what RLS lets the viewer see, e.g. "Regional Director view: Northeast region" (Phase 6). |
| Navigation | A page navigator (Insert → Buttons → Navigator → Page navigator) at the top right (x 930, y 20, w 334, h 32). Hide the Rep Scorecard, tooltip and QA pages from it. |
| Colors | The theme's 8 categorical slots are assigned in fixed order, never cycled. **Respivra is always slot 1 (blue #257DE0)**. The competitor segments take slots 2–4 in this order: Triple competitor (orange), LAMA/LABA competitor (aqua), ICS/LABA competitor (yellow). Status colors (good #0AAC23, warning #FBB315, bad #DC3C3D) are used only for status, and always with a text label. |
| Contrast | Slots 2–5 are below 3:1 against white, so every chart using them **must show data labels or ship a table view** (see the validation note in §12). |
| Axes | One value axis per chart, never a dual axis. Use gridlines on the value axis only, and no axis titles unless the unit is not in the visual title. |
| Lines | 2 px, markers off, except for the last-point marker on trend lines. |
| Labels | Label only selected points: the last point, or the top and bottom bars. Never put a number on every point. |
| Titles | Use a sentence for the title ("Respivra share rose in every region"), not just a field name. Where the title must follow a slicer, use the `7 Display` measures (Format → Title → fx). |
| Interactions | The Pay Curve chart on the Simulator page gets Edit interactions → None to every other visual (§8). |

**Sync slicers** (View → Sync slicers): `Dim_Territory[region_name]` and
`Dim_Territory[district_name]` are synced across Executive Summary, Sales
Performance, Market & Competition, Pay-for-Performance and Prescriber Targeting.

---

## 2. Page 1: Executive Summary

**Question it answers:** how did Respivra and the 2024 IC plan perform overall?

| # | Visual | Position (x, y, w, h) | Fields / measures | Format |
|---|---|---|---|---|
| 1.1 | Slicer, dropdown | 16, 68, 200, 40 | `Dim_Territory[region_name]` | Multi-select, "All" option on |
| 1.2 | Slicer, tile (hidden by bookmark) | 228, 68, 300, 40 | `Dim_Plan[plan_name]` | Single select; driven by the plan bookmarks (§10) |
| 1.3 | Card (new) × 6 | 16, 120, 1248, 110 (6 equal cards) | `Respivra TRx (Plan Year)` (reference label: `Respivra TRx YoY %`, filtered to 2024 on the visual) · `Respivra Share %` (ref: `Share Change vs PY (pts)`) · `Attainment %` · `IC Payout $` (ref: `IC Spend vs Budget %`) · `% Rep-Quarters Below Threshold` · `IC Cost per Respivra TRx` | Callout 26 pt; reference labels 10 pt #666666. Visual filter on cards 1–2: `Dim_Date[year]` = 2024 |
| 1.4 | Line chart | 16, 242, 820, 300 | X `Dim_Date[month_start]` (continuous) · Y `Metric Selector` (field parameter) | Title fx = `[Title Metric Trend]`. Put a small `Metric Selector` slicer (dropdown, single select) in the top right corner of the visual (x 640, y 248, w 190, h 32) |
| 1.5 | Bar chart (clustered) | 848, 242, 416, 300 | Y `Dim_Territory[region_name]` · X `Attainment %` | Sort descending. Analytics → Constant line at 1 (100%), dashed #C2C2C2, labelled "Quota". Data labels on |
| 1.6 | Text box "What the year-end review found" | 16, 554, 820, 150 | Static text (below) | 11 pt; each line starts with a bold lead word |
| 1.7 | Card (new), 3 cards | 848, 554, 416, 150 | `IC Budget $` · `Misallocated Pay $` (reference label: `Overpaid $` / `Underpaid $`) · `Avg Comp 2 Payout %` | Same style as 1.3 |

Text for 1.6. Keep these sentences in sync with `docs/assumptions.md` §4:
- **Growth beat a soft quota:** national attainment was 103% because the 2024 quota assumed 22% growth and Respivra grew 26%.
- **The threshold never bit:** 100% of rep-quarters were paid, and no territory finished the year below 75%.
- **The share component paid by the calendar:** it paid 116% in Q1 and 37% by Q4 as share growth slowed.
- **Quota setting moved pay:** about $53K went to reps with soft quotas and $39K was withheld from reps with stretched quotas.

---

## 3. Page 2: Sales Performance

**Question:** which regions, districts and territories under- or over-perform?

| # | Visual | Position | Fields / measures | Format |
|---|---|---|---|---|
| 2.1 | Slicers | 16, 68: region (200) · district (200) · `Dim_Date[year_quarter]` (dropdown, 200; filter to 2024 quarters) | | |
| 2.2 | Matrix | 16, 120, 760, 584 | Rows: `Dim_Territory` **Geography** hierarchy (Region → District → Territory). Values: `Respivra TRx (Plan Year)`, `Quota TRx`, `Attainment %`, `Quota Gap TRx`, `Respivra TRx YoY %`, `Respivra Share %`, `Share Change vs PY (pts)`, `Attainment Rank` | Stepped layout; expand to District by default. **Conditional formatting:** `Attainment %` background is diverging (min 0.85 = #EC4647, centre 1.00 = #EFEFEF, max 1.15 = #257DE0); `Quota Gap TRx` uses data bars (positive #257DE0, negative #EC4647). Add the drill-through to Rep Scorecard on Territory rows (§5) |
| 2.3 | Line chart | 788, 120, 476, 280 | X `Dim_Date[month_start]` (filter 2024) · Y `Respivra TRx`, `Respivra TRx PY` | Respivra TRx = slot 1, PY = #C2C2C2 dashed. Both are TRx on one scale. Title: "Monthly Respivra TRx vs 2023" |
| 2.4 | Bar chart | 788, 412, 476, 292 | Y `Dim_Territory[territory_name]` · X `Metric Selector` | Top N filter on territory_name: top 10 by `Attainment %`. Duplicate the visual as a bottom 10 version and swap the two with a bookmark toggle "Top 10 / Bottom 10" (optional). Tooltip page: **TT Territory** (§6) |

---

## 4. Page 3: Market & Competition

**Question:** where does Respivra win share, and against which competitors?

| # | Visual | Position | Fields / measures | Format |
|---|---|---|---|---|
| 3.1 | Slicers | 16, 68: region · `Dim_Prescriber[specialty_group]` · `Dim_Product[product_type]` | | |
| 3.2 | 100% stacked column | 16, 120, 620, 290 | X `Dim_Date[year_quarter]` · Y `TRx` · Legend `Dim_Product[competitive_segment]` | Segment colors per §1 (Respivra slot 1). 2 px white gap between segments (column spacing). Data labels on (contrast relief) |
| 3.3 | Filled map (or Azure map) | 648, 120, 616, 290 | Location `Dim_Prescriber[state]` · Color saturation `Respivra Share %` | Sequential blue (#CCE3FD → #0E3D7E). Tooltip: Market TRx, Respivra Share %, Share Change vs PY. *Fallback if maps are disabled in your tenant:* a bar chart of the top 15 states by `Respivra Share %` |
| 3.4 | Bar chart | 16, 422, 400, 282 | Y `Dim_Prescriber[specialty_group]` · X `Respivra Share %` | Single series (slot 1); data labels on |
| 3.5 | Matrix | 428, 422, 548, 282 | Rows `Dim_Product[therapeutic_class]` → `Dim_Product[product_name]` · Values `TRx`, `Product Share of Market %`, `TRx YoY %`, `Product Share Change vs PY (pts)` | Visual filter `Dim_Date[year]` = 2024. Diverging font color on the change column |
| 3.6 | Line chart | 988, 422, 276, 282 | X `Dim_Date[year]` · Y `Respivra Share % (CMS Annual)` | 3 points (2022–24), all labelled. Title: "Respivra share, 2022–2024 (CMS annual)" |

---

## 5. Page 4: Rep Scorecard (drill-through target)

**Question:** how is one territory and its rep doing, and why?

Page settings: Page information → Page type **Drill through**; drill-through field
`Dim_Territory[territory_name]`; Keep all filters **On**. Desktop adds a Back
button automatically; place it at x 16, y 20.

| # | Visual | Position | Fields / measures | Format |
|---|---|---|---|---|
| 4.1 | Card (title) | 60, 16, 900, 44 | `[Title Scorecard]` | 16 pt Semibold, no background |
| 4.2 | Card (new) × 8 | 16, 68, 1248, 100 | `Attainment %`, `Respivra Share %`, `Share Change vs PY (pts)`, `IC Payout $`, `Payout % of Target`, `Calls per Rep-Month`, `Target Reach %`, `Vacant Months` | Second row of reference labels: `Quota vs Formula` on the attainment card |
| 4.3 | Clustered column | 16, 180, 500, 260 | X `Dim_Date[year_quarter]` (2024) · Y `Respivra TRx (Plan Year)`, `Quota TRx` | Respivra slot 1, Quota #C2C2C2. Both are TRx on one scale |
| 4.4 | Line chart | 528, 180, 736, 260 | X `Dim_Date[month_start]` · Y `Respivra Share %` | Title: "Respivra share by month (2023–2024)" |
| 4.5 | Table | 16, 452, 640, 252 | `Dim_Rep[rep_name]`, `Dim_Date[year_quarter]`, `Fact_Payout[attainment]`, `Fact_Payout[comp1_payout_pct]`, `Fact_Payout[share_change_pts]`, `Fact_Payout[comp2_payout_pct]`, `Fact_Payout[total_payout_pct]`, `Fact_Payout[payout_amount]`, `Fact_Payout[fair_payout_amount]`, `Fact_Payout[over_under_paid]` | Visual filter `Fact_Payout[plan_name]` = "2024 Current Plan" (the plan bookmarks update it). Title: "Payout audit trail (matches fact_payout.csv)" |
| 4.6 | Table | 668, 452, 596, 252 | `Dim_Prescriber[prescriber_name]`, `[specialty_group]`, `[decile_2024]`, `[target_tier]`, `Respivra TRx (Plan Year)`, `Prescriber Respivra Share 2024`, `Calls`, `Opportunity TRx` | Top N 15 by `Opportunity TRx`. Title: "Biggest share opportunities in this territory" |

**Tooltip page "TT Territory"** (Page information → Allow use as tooltip; Canvas →
Tooltip, 320 × 240): a card for `[Title Scorecard]`, then a multi-row card with
`Attainment %`, `Respivra Share %`, `Share Change vs PY (pts)`, `IC Payout $`,
`Payout % of Target`, `Dim_Territory[district_manager]` and
`Dim_Territory[quota_setting]`. Assign it (Format → Tooltips → Page) to visuals 2.4,
5.2 and 7.4.

---

## 6. Page 5: Pay-for-Performance

**Question:** did pay track performance, who was over- or under-paid, and were quotas fair?

| # | Visual | Position | Fields / measures | Format |
|---|---|---|---|---|
| 5.1 | Bookmark buttons | 16, 68, 380, 36 | "Current 2024 plan" / "Proposed 2025 plan" (§10) | Selected state: fill #257DE0, white text |
| 5.2 | Scatter | 16, 120, 620, 380 | X `Rep Attainment %` · Y `Payout % of Target` · Values `Dim_Rep[rep_name]` · Legend `Dim_Territory[quota_setting]` | Title fx `[Title Plan]`. Legend colors: In line = slot 1, Above formula = slot 2, Below formula = slot 3 (no more than 3 for scatter). Markers 8 px with a 2 px white ring. Constant lines at X = 1 and Y = 1. Tooltip page TT Territory |
| 5.3 | Card (new) × 5 | 648, 120, 616, 100 | `IC Payout $`, `IC Spend vs Budget %`, `% Rep-Quarters Below Threshold`, `Overpaid $`, `Underpaid $` | `% Rep-Quarters Below Threshold` is the card that changes most between the two plan bookmarks (0% → 5.5%). Overpaid and Underpaid appear side by side because the net figure hides the ~$91K moved |
| 5.4 | Bar chart | 648, 232, 616, 268 | Y `Dim_Territory[territory_name]` · X `Over/Under Paid $` | Top N 12 by absolute value: add a visual filter on territory_name, Top 6 by `Over/Under Paid $` plus Bottom 6, using two visuals or the "Top N" plus a sort. Conditional color rule: > 0 = #F47230 "overpaid", < 0 = #257DE0 "underpaid"; data labels on. Title: "Quota setting moved pay to the wrong territories" |
| 5.5 | Clustered column | 16, 512, 620, 192 | X `Fact_Payout[quarter]` · Y `Avg Comp 1 Payout %`, `Avg Comp 2 Payout %` | Title: "The share component paid less every quarter". Data labels on |
| 5.6 | Column (histogram) | 648, 512, 616, 192 | X `Payout Band[band_label]` · Y `Rep-Quarters in Band (Plan)` | Single series slot 1; 2 px gaps; data labels on |

---

## 7. Page 6: Plan Simulator

**Question:** what would a different plan cost, and how would it spread pay?

| # | Visual | Position | Fields / measures | Format |
|---|---|---|---|---|
| 6.1 | Slicers (single value, slider) × 5 | Left rail x 16, w 260, from y 120, h 64 each | `'Sim Threshold'[Threshold]`, `'Sim Accelerator'[Accelerator Slope]`, `'Sim Accelerator End'[Accelerator End]`, `'Sim Cap'[Cap]`, `'Sim Attainment Weight'[Attainment Weight]` | Slicer style **Single value** (a what-if slider). Leave them unselected for the defaults (= 2024 plan) |
| 6.2 | Slicer, dropdown | 16, 460, 260, 56 | `'Sim Share Grid'[Share Grid]` | Single select |
| 6.3 | Buttons | 16, 528, 260, 80 | "Reset to 2024 plan" · "Load proposed 2025 plan" (bookmarks, §10) | |
| 6.4 | Card (new) × 5 | 288, 120, 976, 100 | `Sim Payout $` (ref `Sim vs Current $`), `Sim Spend vs Budget %`, `Sim % Below Threshold`, `Sim Median Payout %`, `Sim Share Weight` | Conditional color on `Sim Spend vs Budget %`: > 1.0 bad, ≤ 1.0 good, with the text "over / within budget" |
| 6.5 | Line chart | 288, 232, 480, 300 | X `'Pay Curve Points'[attainment]` (continuous) · Y `Curve 2024 Current %`, `Curve 2025 Proposed %`, `Sim Curve Payout %` | 2024 = #C2C2C2, Proposed = slot 2, Simulated = slot 1 at 3 px. Label each line at its right end instead of a legend. **Edit interactions: None to every other visual** |
| 6.6 | Clustered column | 780, 232, 484, 300 | X `Payout Band[band_label]` · Y `Rep-Quarters in Band (Plan)` (with the Dim_Plan slicer on 2024), `Sim Rep-Quarters in Band` | 2024 = #C2C2C2, Simulated = slot 1. Title: "How the simulated plan spreads pay" |
| 6.7 | Table | 288, 544, 976, 160 | `Scenario_Results`: `plan_name`, `ic_spend`, `spend_vs_budget`, `pct_rep_quarters_below_threshold`, `payout_pct_median`, `top_vs_bottom_quartile_pay_ratio`, `corr_attainment_payout`, `underpaid_from_quota_setting` | Title: "Pre-computed scenarios (Python engine, national)" |

Note for viewers (text box under 6.3): "Each rep-quarter is recalculated live from its
2024 TRx, quota and share change. At the default settings the simulator equals the
2024 plan to the cent (see Methodology)."

---

## 8. Page 7: Prescriber Targeting

**Question:** which high-potential prescribers write little Respivra, and does call effort reach them?

| # | Visual | Position | Fields / measures | Format |
|---|---|---|---|---|
| 7.1 | Slicers | 16, 68: region · district · `Dim_Prescriber[specialty_group]` · `[decile_band]` · `[target_tier]` | | |
| 7.2 | Card (new) × 4 | 16, 120, 1248, 96 | `High-Potential Low-Share Prescribers`, `High-Potential Low-Share Opportunity TRx`, `Target Reach %`, `% Writers for 80% of Respivra TRx` | |
| 7.3 | Scatter | 16, 228, 620, 476 | X sum of `Dim_Prescriber[market_trx_2024]` · Y `Prescriber Respivra Share 2024` · Values `Dim_Prescriber[npi]` · Size `Opportunity TRx` · Legend `Dim_Prescriber[target_tier]` | Visual filter `decile_2024` ≥ 8 (≈ 4,000 points; set Format → Markers → high-density sampling on). Constant line Y = `[Benchmark Respivra Share 2024]` (fx). Legend colors A/B/C/Non-target = slots 1–4 |
| 7.4 | Table | 648, 228, 616, 300 | `prescriber_name`, `specialty`, `city`, `state`, `Dim_Territory[territory_name]`, `decile_2024`, `target_tier`, `market_trx_2024`, `Prescriber Respivra Share 2024`, `Opportunity TRx`, `Calls` | Top N 50 by `Opportunity TRx`. Data bars on Opportunity TRx. Tooltip page TT Territory |
| 7.5 | Line chart (Pareto) | 648, 540, 616, 164 | X `Dim_Prescriber[respivra_writer_pctile_2024]` (continuous, 1–100) · Y `Pareto Cum % Respivra TRx` | Constant line Y = 0.8, labelled "80% of Respivra TRx". Title: "39% of writers produce 80% of Respivra TRx" (check the number against card 7.2) |

---

## 9. Page 8: Methodology

Text boxes, adapted from `docs/assumptions.md`:
1. **Data:** CMS Medicare Part D Prescribers by Provider and Drug, 2022–2024, filtered to an 18-product respiratory maintenance basket, 50 states plus DC, and 10 target specialties. Respivra is the renamed proxy brand.
2. **Real vs synthetic:** a two-column table. Real: prescriptions, prescriber specialty and location. Synthetic (seeded): monthly split, territories, roster, quotas, calls, payouts.
3. **CMS limitations:** rows under 11 claims are suppressed; claims include refills; Medicare Part D only (not commercial).
4. **Plan design:** a table visual of `Dim_PayCurve` (both plans) and `Dim_ShareGrid` (`band_label`, `payout_pct`).
5. **Validation:** a card showing `[Recon Status]` and a line of text: "DAX payouts reconcile to the Python audit engine to the cent; monthly TRx reconciles to CMS annual totals."
6. A screenshot of the model diagram (Model view, exported) for the README.

---

## 10. Bookmarks

Create them in View → Bookmarks. For each one, untick **Display** and **Current
page** unless the table says otherwise, and use **Selected visuals** where it says so.

| Bookmark | State captured | Scope |
|---|---|---|
| Current 2024 plan | `Dim_Plan[plan_name]` = 2024 Current Plan on slicer 1.2 and its synced copies; visual filter on 4.5 = 2024 Current Plan | Data only; selected visuals = plan slicers and table 4.5 |
| Proposed 2025 plan | Same as above with Proposed 2025 Plan | Same |
| Simulator: reset | All six simulator slicers cleared (sliders back to defaults) | Data; selected visuals = 6.1, 6.2 |
| Simulator: proposed 2025 | Threshold 90%, Accelerator 3.00×, Accelerator End 120%, Cap 200%, Attainment Weight 85%, Share Grid = mature-brand grid | Same |

Make the plan slicer (1.2) a synced, hidden slicer on Pay-for-Performance and the
Simulator, so the bookmark buttons on page 5 change every payout measure.
Expected values after clicking each bookmark are in `powerbi/qa/expected_values.csv`.

---

## 11. QA page (hidden)

Add a hidden page called "QA". It holds a table visual with each measure from the
`9 Reconciliation` folder, plus `[Recon Status]` as a card. Required results:

| Measure | Must be |
|---|---|
| Recon Payout Diff $ (2024) | $0.00 (±$0.05) |
| Recon Payout Diff $ (2025 Proposed) | $0.00 (±$0.05) |
| Recon Max Row Diff $ (2024) | ≤ $0.01 |
| Recon Max Attainment Diff | < 0.000001 |
| Recon Monthly vs Annual TRx Diff | 0 |
| Recon Max Curve Diff (2024) | ≤ 0.00005 |
| Recon Status | ✔ DAX reconciles to Python audit copy |

Then compare the headline numbers with `powerbi/qa/expected_values.csv` (generated
by `scripts/05b_expected_values.py`). Every KPI on pages 1, 5 and 6 should match.

---

## 12. Accessibility and validation notes

- The categorical palette was checked with the data-viz validator (light surface #FFFFFF). There are no failures. The worst adjacent colorblind separation is ΔE 11.8, and the worst normal-vision separation is ΔE 20.5. Slots 2–5 are WARN on contrast (below 3:1), and that is why charts using them carry data labels.
- Set alt text on every visual (Format → General → Alt text): one sentence giving the finding.
- Set the tab order (View → Selection → Tab order) to follow the reading order: header, slicers, cards, charts.
- Status colors always appear next to a word ("over budget", "underpaid"), never on their own.
