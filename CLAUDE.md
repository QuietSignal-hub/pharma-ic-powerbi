# CLAUDE.md — Pharma Sales IC Analytics (Power BI portfolio project)

## Project
Portfolio project for Incentive Compensation / Commercial Ops / BI Analyst roles.
Fictional company **Aerovant Pharma**, fictional COPD triple-therapy inhaler **Respivra**.
Prescription data = CMS Medicare Part D Prescribers by Provider and Drug (2022–2024),
with **Trelegy Ellipta used as the proxy for Respivra**. Sales force, roster, quotas,
calls and payouts are synthetic (seeded).

Scenario: year-end review of the 2024 IC plan → 2025 plan recommendation.
Three questions: performance drivers, pay-for-performance, plan scenario simulation.

## Hard rules
- **Never show "Trelegy" in any report-facing output** (processed data, Power BI, docs, screenshots). Use "Respivra". Raw files in `data/raw/` keep CMS names and are gitignored.
- **Never present synthetic fields as real CMS data.** Label synthetic tables/columns clearly.
- **Every synthetic assumption goes in `docs/assumptions.md`.**
- **Fixed random seed** (`config.RANDOM_SEED`) for all synthetic generation.
- All tunable constants (basket, specialties, states, dataset IDs, seed, paths) live in `scripts/config.py`.
- Validate as you go: row counts, monthly→annual reconciliation, payout sanity checks.

## Environment
- Python 3.12 venv at `.venv/` (`/opt/homebrew/bin/python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt`). System python3 is 3.15 and lacks pandas wheels.
- Run scripts from repo root: `.venv/bin/python scripts/01_extract_cms.py`.

## CMS API facts (verified 2026-12-24)
- Base: `https://data.cms.gov/data-api/v1/dataset/<uuid>/data`; `/data/stats` returns `found_rows`; `/data-viewer?size=1` returns `meta.headers`.
- Filter syntax: `filter[g][condition][path]=Gnrc_Name&filter[g][condition][operator]=IN&filter[g][condition][value][]=...`; simple equality `filter[Col]=value`.
- Page size silently capped (asked 10,000 → got 6,500); script uses 5,000 and advances offset by rows received.
- All values come back as strings; blanks = suppressed (<11) cells.
- `Prscrbr_Type` uses `"Allergy/ Immunology"` (with a space).
- By-Provider `Prscrbr_Zip5` loses leading zeros (New England/NJ ZIPs come as 4 digits); always zero-pad.
- Without `column=`, pages run ~1,500 rows/s; with a short `column=` list, ~9,000 rows/s.
- Pipeline run order: 01 → 01b → 02 → 03 → 04 → 05 → 05b → 06 → 07 (02 needs the 01b geo files; 06 renders README figures into docs/images/).

## Pipeline status
| Phase | Script / artifact | Status |
|---|---|---|
| 1 Extract | `scripts/01_extract_cms.py` → `data/raw/cms_partd_basket_<year>.csv`, `data/extract_manifest.json` | Done (2026-12-24) |
| 2 Clean | `scripts/02_clean_cms.py` → `data/processed/` (fact_rx_annual, dim_prescriber, dim_product, cleaning_log) | Done (2026-12-25) |
| 1b Geo | `scripts/01b_extract_provider_geo.py` → `data/raw/cms_partd_provider_geo_<year>.csv` (ZIP5, RUCA) | Done (2026-12-25) |
| 3 Synthetic | `scripts/03_generate_synthetic.py` → `data/synthetic/` (alignment, roster, monthly Rx, quotas, calls, dates, RLS) | Done (2026-12-25) |
| 4 Payouts | `scripts/04_calc_payouts.py` → `fact_payout.csv` (audit copy), curve/grid tables, `scenario_results.csv` | Done (2026-12-25) |
| 5 Power BI model | `scripts/05_build_model.py` → `powerbi/AerovantIC.SemanticModel` (TMDL, from `powerbi/dax/measures.dax`), `scripts/05b_expected_values.py` → `powerbi/qa/`, `powerbi/theme/theme.json`, `powerbi/report_spec.md` | Model done (2026-12-25); report pages to be built in Desktop (Windows VM) |
| 6 RLS + publish | Security measures (`8 Security`), `powerbi/qa/expected_values_rls.csv`, `powerbi/publish_guide.md`; real login only in gitignored `data/local/sec_user_access_local.csv` | Prepared (2026-12-25); Jayesh publishes from Desktop (RLS copy + no-RLS public copy for Publish to web) |
| 7 Deliverables | README with figures (`scripts/06_readme_figures.py`), `docs/insights_memo.md` + PDF (`scripts/07_memo_pdf.py`), résumé bullets and interview prep in gitignored `career/` | Done except Desktop screenshots and live link (2026-12-25) |

## Power BI working rules
- `powerbi/dax/measures.dax` is the measure source of truth; `scripts/05_build_model.py` regenerates `AerovantIC.SemanticModel/definition/` from it plus the table spec in the script (it wipes and rewrites that folder). Never hand-edit the generated TMDL.
- The report layer (`AerovantIC.Report/`) is built in Desktop and never overwritten by scripts.
- Power BI Desktop runs on Jayesh's Windows VM/PC; this Mac cannot open or test the PBIP. Validate with 05 and 05b, then Jayesh checks the QA page in Desktop.
- Payout money is rounded to cents half away from zero (matches DAX ROUND), in 04 and 05b.
- Parquet outputs are written with gzip compression so every file stays under GitHub's 25 MB web-upload limit (largest ≈ 20 MB); Power BI reads gzip Parquet natively.

- README reconciliation wording is softened ("verified by a Python replay of the DAX") until Jayesh confirms the Desktop QA page shows ✔; then restore the firm "DAX reconciles to the cent" claim in README lines 5, the pipeline diagram and the features list, and drop the caveat in career/resume_and_interview.md.

## Decisions log
- Market basket keyed on exact `Gnrc_Name` (9 molecules); includes Bevespi (LAMA/LABA) and all generics/branded generics, rolled up by `molecule_family`.
- Specialties: brief's 6 + close variants (Family Medicine, General Practice, Critical Care, Geriatric Medicine), mapped to 4 specialty groups.
- Extraction keeps all specialties/states; filtering happens in Phase 2 so dropped volume is measurable.
- Prescriber universe uses each NPI's latest-year attributes for all years (stable YoY, one territory per NPI). Final universe: 206,166 NPIs; Respivra share 25.3% / 30.3% / 35.2% (2022–24).
- Deciles: volume-based on 2024 market TRx (D10 = top ~10% of volume); 0 = no 2024 TRx.
- Processed output: Parquet facts and large dims, CSV for small dims; `data/processed/` is committed.
- Territories: ZIP-based, 4 regions / 12 districts / 120 territories, balanced on 2023 market TRx (CV 4%). NY split at ZIP3 120. LA/AR sit in the West region.
- Monthly split uses Denton temporal disaggregation per territory × product across 2022–24 (continuous Dec→Jan at territory level). Per-year ramps (national jump) and a national-only Denton profile (territory steps every January, noise in Q1 share change) were both dropped.
- 2024 quota goal = 2023 Respivra × 1.22 (70/30 history/potential); national attainment 103.3%. 8 planted mis-set quotas, 6 vacancies, 4 effort exceptions; answer key in `data/synthetic/_answer_key.json` (never load it into Power BI).
- Finding to carry into Phase 4: no territory falls below the 75% threshold for the year, so the threshold is close to irrelevant (candidate 2025 recommendation).
- IC plans live in `config.IC_PLANS` (2024_CURRENT, 2025_PROPOSED) with single-lever `IC_SCENARIOS`. DAX payout measures must reconcile to `data/synthetic/fact_payout.csv` (to the cent).
- 2024 share grid calibrated from the 2023 trend (100% at +1.0–1.5 pts QoQ); leavers forfeit their exit quarter; budget = 120 × $35K = $4.2M.
- 2024 results: spend 96.7% of budget ($4.06M), 100% of rep-quarters paid, top/bottom quartile pay 1.41×, corr 0.85, comp2 116%→37% Q1→Q4, $91K of pay moved by mis-set quotas.
- Proposed 2025: threshold 90%, 3× accelerator 100–120%, 85/15, mature-brand grid (100% at +0.25–0.75 pts) + quota governance. On 2024 data: 102.8% of budget ($4.32M), 2.07× top/bottom, corr 0.91, 5.5% of rep-quarters below threshold; pay moved by bad quotas doubles to $186K. A steeper curve magnifies quota errors, so the quota fix is part of the recommendation.
- Phase 5: PBIP/TMDL model generated and validated by script; 17 import + 9 calculated tables, 17 relationships, 3 RLS roles, 119 measures in 10 folders. `Dim_Rep` not related to `Dim_Territory` (avoids an ambiguous path). Simulator measures recompute payouts from Fact_Payout inputs and reconcile to the cent (Python emulation in 05b). Report pages are built by hand from `powerbi/report_spec.md`.

