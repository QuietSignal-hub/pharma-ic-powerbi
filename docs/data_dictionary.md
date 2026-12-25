# Data Dictionary

**Source flags:** 🟦 Real CMS field · 🟧 Synthetic field · 🧮 Derived/calculated

---

## Raw layer: `data/raw/cms_partd_basket_<year>.csv` 🟦
Produced by `scripts/01_extract_cms.py`. One row per **prescriber NPI × brand × generic** for one
data year, limited to the 9-molecule market basket. Values are stored exactly as CMS serves them
(text; blank = suppressed). Gitignored: regenerate with the script.

| Column | Type (after Phase 2) | Description |
|---|---|---|
| `Prscrbr_NPI` | text (10-digit) | National Provider Identifier of the prescriber |
| `Prscrbr_Last_Org_Name` | text | Prescriber last name or organisation name |
| `Prscrbr_First_Name` | text | Prescriber first name (blank for organisations) |
| `Prscrbr_City` | text | City of practice address |
| `Prscrbr_State_Abrvtn` | text | State/territory code of practice address |
| `Prscrbr_State_FIPS` | text | State FIPS code |
| `Prscrbr_Type` | text | Prescriber specialty, from claims or NPPES |
| `Prscrbr_Type_Src` | text | Source of specialty (`Claim-Specialty`, `NPPES-Specialty`) |
| `Brnd_Name` | text | Drug brand name (generic name for unbranded generics) |
| `Gnrc_Name` | text | Generic (molecule) name, truncated by CMS |
| `Tot_Clms` | integer | Total Part D claims incl. refills → **TRx** in this project |
| `Tot_30day_Fills` | decimal | Claims standardised to 30-day supply equivalents |
| `Tot_Day_Suply` | integer | Total days' supply dispensed |
| `Tot_Drug_Cst` | decimal (USD) | Gross drug cost paid (pre-rebate) |
| `Tot_Benes` | integer, nullable | Unique beneficiaries; **blank if 1–10 (suppressed)** |
| `GE65_Sprsn_Flag` | text | Suppression flag for 65+ claim fields (`*` = <11, `#` = counter-suppressed) |
| `GE65_Tot_Clms` | integer, nullable | Claims for beneficiaries 65+ |
| `GE65_Tot_30day_Fills` | decimal, nullable | 30-day fills, 65+ |
| `GE65_Tot_Drug_Cst` | decimal, nullable | Drug cost, 65+ |
| `GE65_Tot_Day_Suply` | integer, nullable | Days' supply, 65+ |
| `GE65_Bene_Sprsn_Flag` | text | Suppression flag for 65+ beneficiary count |
| `GE65_Tot_Benes` | integer, nullable | Beneficiaries 65+ |

Official definitions: CMS data dictionary,
https://data.cms.gov/resources/medicare-part-d-prescribers-by-provider-and-drug-data-dictionary

## Raw layer: `data/raw/cms_partd_provider_geo_<year>.csv` 🟦
Produced by `scripts/01b_extract_provider_geo.py` from CMS *Part D Prescribers – by Provider* (one row per
NPI per year): `Prscrbr_NPI`, `Prscrbr_State_Abrvtn`, `Prscrbr_Zip5` (leading zeros lost at source),
`Prscrbr_RUCA`, `Prscrbr_RUCA_Desc`. Used only for ZIP-based territory alignment and urbanicity.

## Extraction manifest: `data/extract_manifest.json` 🧮
Committed audit file. Per year: API total rows, basket rows, rows written, validation checks
(count match, no duplicate keys, all rows in basket, no blank `Tot_Clms`), SHA-256 of the raw
file, and profiles (rows by brand / generic / specialty / state, TRx by brand).

---

## Processed layer (`data/processed/`)
Produced by `scripts/02_clean_cms.py`. Universe: target specialties in the 50 states + DC (see
`docs/assumptions.md` §2). The proxy brand appears only as **Respivra**.

### `fact_rx_annual.parquet` 🟦 (1,302,959 rows)
Grain: **year × prescriber × product**. Annual CMS totals; Phase 3 splits them into months.

| Column | Type | Description |
|---|---|---|
| `year` | int16 | Data year (2022–2024) |
| `npi` | text | Prescriber NPI → `dim_prescriber.npi` |
| `product_id` | int16 | → `dim_product.product_id` |
| `trx` | int64 | Total claims incl. refills (`Tot_Clms`) = **TRx** |
| `fills_30day` | float | 30-day-equivalent fills (`Tot_30day_Fills`) |
| `days_supply` | int64 | Days' supply (`Tot_Day_Suply`) |
| `drug_cost` | float (USD) | Gross drug cost, pre-rebate (`Tot_Drug_Cst`) |
| `benes` | Int64, nullable | Unique beneficiaries; null when suppressed (1–10) |
| `benes_suppressed` | bool | True when `benes` is suppressed (~80% of rows) |

### `dim_prescriber.parquet` 🟦🧮 (206,166 rows)
Grain: **one row per NPI**. Attributes come from the NPI's most recent year.

| Column | Type | Description |
|---|---|---|
| `npi` | text | National Provider Identifier (key) 🟦 |
| `last_name`, `first_name` | text | Prescriber name 🟦 |
| `city`, `state`, `state_fips` | text | Practice location (latest year) 🟦 |
| `zip5`, `zip3` | text | Practice ZIP (CMS by Provider, zero-padded) 🟦 |
| `ruca` | text | Rural-Urban Commuting Area code of the practice ZIP 🟦 |
| `urbanicity` | text | Metropolitan / Micropolitan / Small town / Rural / Unknown 🧮 |
| `specialty` | text | CMS specialty, display-cleaned 🟦 |
| `specialty_group` | text | Primary Care / NP/PA / Pulmonology / Allergy/Immunology 🧮 |
| `specialty_source` | text | CMS specialty source (Claim / NPPES) 🟦 |
| `attr_year` | int16 | Year the attributes were taken from 🧮 |
| `first_year`, `last_year`, `n_years_active` | int | Years the NPI appears in the basket 🧮 |
| `market_trx_2024` | int64 | 2024 basket TRx (all 18 products) 🧮 |
| `respivra_trx_2024` | int64 | 2024 Respivra TRx 🧮 |
| `respivra_share_2024` | float, nullable | Respivra ÷ market TRx, 2024; null if no 2024 TRx 🧮 |
| `decile_2024` | int64 | Volume-based market decile, 10 = highest; 0 = no 2024 TRx 🧮 |
| `respivra_rank_2024` | Int64, nullable | Rank by 2024 Respivra TRx (1 = largest writer); null for non-writers 🧮 |
| `respivra_writer_pctile_2024` | Int64, nullable | Top-N% bucket of Respivra writers (1 = top 1% … 100); null for non-writers. Pareto axis 🧮 |
| `opportunity_trx_2024` | int64 | max(0, round(market_trx_2024 × national Respivra share − respivra_trx_2024)): TRx gained at national share 🧮 |

Territory assignment is added in Phase 3 (synthetic 🟧).

### `dim_product.csv` 🟦⚙️ (18 rows)
| Column | Type | Description |
|---|---|---|
| `product_id` | int | Key; 1 = Respivra, then class order, brands before generics |
| `product_name` | text | Report-facing product name |
| `product_type` | text | Brand / Branded generic / Generic |
| `generic_name` | text | CMS generic name (truncated by CMS) |
| `molecule_family` | text | Molecule combination, for roll-ups across brand and generic |
| `therapeutic_class` | text | Triple (ICS/LAMA/LABA) / LAMA/LABA / ICS/LABA |
| `competitive_segment` | text | Respivra / Triple competitor / LAMA/LABA competitor / ICS/LABA competitor |
| `is_our_brand` | bool | True only for Respivra |
| `sort_order` | int | Display order for visuals |

### `cleaning_log.json` 🧮
Filter waterfall (rows, prescribers, market TRx, Respivra TRx and share per step and year), TRx dropped by
state code and by specialty, decile profile, validation checks and output row counts.

## Synthetic layer (`data/synthetic/`) 🟧
Produced by `scripts/03_generate_synthetic.py` (seeded). **All fictional**, except that the monthly Rx
values are allocations of real CMS annual totals. Rules: `docs/assumptions.md` §3.

### `fact_rx_monthly_<year>.parquet` 🟦→🟧 (2023, 2024)
Grain: **month × prescriber × product**; rows with 0 TRx are omitted. Sums to `fact_rx_annual` exactly.

| Column | Type | Description |
|---|---|---|
| `month_start` | date | First day of the month → `dim_date.date` |
| `npi` | text | → `dim_prescriber.npi` |
| `product_id` | int16 | → `dim_product.product_id` |
| `trx` | int32 | Monthly TRx (allocated) |
| `fills_30day` | float | Monthly 30-day fills (allocated, exact to 0.1) |
| `drug_cost` | float | Monthly gross cost (allocated, exact to $0.01) |

### `fact_quota.csv` 🟧
Grain: **territory × quarter (2024)**. `territory_id`, `year`, `quarter`, `quarter_start`, `quota_trx` (Respivra TRx goal).

### `territory_quota_basis.csv` 🟧🧮
One row per territory: `respivra_trx_py` and `market_trx_py` (2023, real), `quota_share_formula`,
`quota_formula` (70/30 history/potential blend × national goal), `quota_annual` (set quota) and
`quota_vs_formula` (set ÷ formula; values far from 1.0 point to a mis-set quota).

### `fact_calls_2024.parquet` 🟧
Grain: **month × rep × prescriber**. `month_start`, `rep_id`, `territory_id`, `npi`, `calls`, `target_tier` (A/B/C/Non-target).

### `dim_territory.csv` 🟧
| Column | Description |
|---|---|
| `territory_id` | Key, `D##-T##` (district + territory number) |
| `territory_name` | Highest-volume city, state (numbered if repeated) |
| `district_id`, `district_name`, `region_id`, `region_name` | Sales hierarchy |
| `manager_id` | District Manager → `dim_manager` |
| `current_rep_id` | Rep in seat on 2024-12-31 (blank = vacant) |
| `primary_state`, `states` | Main state and all states covered |
| `n_zip5`, `n_prescribers` | ZIPs and prescribers aligned |
| `pct_prescribers_metro` | Share of prescribers in metropolitan RUCA areas (real-derived) |
| `market_trx_2023`, `respivra_trx_2023`, `respivra_share_2023` | Alignment-basis volume (real-derived) |

### `zip_territory_alignment.csv` 🟧
The ZIP-to-territory (ZTT) file: `zip5` → `territory_id`.

### `prescriber_alignment.parquet` 🟧
One row per NPI: `zip5` used, `zip_imputed`, `territory_id`, `rank_in_territory` (by 2023 market TRx),
`target_tier`, `planned_calls_per_month`. Merged into `Dim_Prescriber` in Power BI.

### `dim_rep.csv` 🟧
`rep_id`, `rep_name`, `first_name`, `last_name`, `email`, `territory_id`, `district_id`, `region_id`,
`manager_id`, `hire_date`, `termination_date`, `status_at_plan_year_end`, `tenure_years`,
`is_new_hire_plan_year`, `base_salary`, `target_incentive_annual`, `effort_index` (synthetic driver of call volume).

### `dim_manager.csv` 🟧
`manager_id`, names, `email`, `title`, `role` (National / Regional Director / District Manager),
`region_id`, `district_id`, `reports_to`.

### `rep_territory_assignment.csv` 🟧
`rep_id`, `territory_id`, `start_date`, `end_date` (blank = still active). Drives payout proration.

### `territory_coverage_monthly.csv` 🟧
Territory × 2024 month: `covered_frac` (share of the month a rep was in seat; < 1 = vacancy).

### `dim_date.csv` 🟧
Daily calendar 2022-01-01 → 2024-12-31: year, quarter, month, names, `year_month`, `year_quarter`,
`month_start`, `quarter_start`, weekday flags, `is_plan_year`.

### `sec_user_access.csv` 🟧
`user_email`, `user_name`, `role`, `region_id`, `district_id`, used for dynamic RLS (Phase 6).

### `territory_quarter_performance.csv` 🟧🧮 (Phase 4)
Territory × 2024 quarter: `respivra_trx`, `market_trx`, `share_pct`, `share_prev_qtr_pct`, `share_prev_year_pct`,
`share_change_qoq_pts`, `share_change_yoy_pts`, `quota_trx`, `fair_quota_trx`, `attainment`, `fair_attainment`.

### `fact_payout.csv` 🟧🧮 (Phase 4, audit copy for DAX reconciliation)
Grain: **plan × rep × quarter** (plans: `2024_CURRENT`, `2025_PROPOSED`, both on 2024 data).

| Column | Description |
|---|---|
| `plan_id`, `plan_name` | Plan version (bookmark toggle) |
| `rep_id`, `territory_id`, `year`, `quarter`, `quarter_start` | Keys |
| `days_in_quarter`, `days_in_seat`, `proration` | Seat time and proration factor |
| `left_before_quarter_end`, `eligible` | Leaver forfeiture flag |
| `quota_trx`, `respivra_trx`, `attainment` | Component 1 inputs (territory, full quarter) |
| `comp1_payout_pct` | Curve payout (1.00 = 100%) |
| `share_metric`, `share_change_pts`, `comp2_payout_pct` | Component 2 inputs and grid payout |
| `weighted_payout_pct`, `total_payout_pct` | Weighted sum, and after the total cap |
| `target_incentive_qtr`, `target_prorated` | $8,750 and the prorated target |
| `payout_earned`, `payout_amount`, `forfeited_amount` | Before forfeit, paid, forfeited |
| `fair_quota_trx`, `fair_attainment`, `fair_total_payout_pct`, `fair_payout_amount` | Same plan against the formula quota |
| `over_under_paid` | `payout_amount − fair_payout_amount` (quota-setting effect) |

### `dim_pay_curve.csv` ⚙️
Per plan: `tier_order`, `tier_name` (Below threshold / Threshold to target / Accelerator / Decelerator /
Post-decelerator / Capped), `attainment_from`, `attainment_to`, `payout_at_from`, `slope`, `cap` (±999 = open-ended).

### `dim_share_grid.csv` ⚙️
Per plan: `band_order`, `share_metric`, `share_change_from_pts`, `share_change_to_pts`, `payout_pct`.

### `pay_curve_points.csv` ⚙️
Per plan: `attainment` 0–200% in 0.5% steps → `payout_pct`, for drawing the curve.

### `scenario_results.csv` 🧮
One row per plan/scenario: spend, spend vs budget and target pool, cost per TRx, % paid, % below threshold,
% at cap, payout percentiles, corr(attainment, payout), component-2 average by quarter, top-vs-bottom quartile
pay ratio, over/under-payment from quota setting, forfeited amount.

### `_answer_key.json` 🟧 (not loaded into Power BI)
The planted patterns (mis-set quotas, vacancies, effort exceptions), used to check that the analysis finds them.

### `synthetic_log.json` 🧮
Validation checks, national goal and attainment, quarter phasing, territory balance, row counts, file hashes.

## Power BI model (star schema)
Built by `scripts/05_build_model.py` into `powerbi/AerovantIC.SemanticModel/definition/` (TMDL). Measures:
`powerbi/dax/measures.dax` (119). Setup and diagram: `powerbi/README.md`.

| Model table | Source | Grain / role | Real or synthetic |
|---|---|---|---|
| `Fact_Rx` | `fact_rx_monthly_2023/2024.parquet` | month × NPI × product | 🟦 volume, 🟧 monthly split |
| `Fact_Rx_Annual` | `fact_rx_annual.parquet` (+ `year_start` = 1 Jan) | year × NPI × product, 2022–24 | 🟦 |
| `Fact_Quota` | `fact_quota.csv` | territory × quarter | 🟧 |
| `Fact_Calls` | `fact_calls_2024.parquet` | rep × NPI × month | 🟧 |
| `Fact_Coverage` | `territory_coverage_monthly.csv` | territory × month | 🟧 |
| `Fact_Payout` | `fact_payout.csv` | plan × rep × quarter (audit copy) | 🟧🧮 |
| `Dim_Date` | `dim_date.csv` | day; marked date table; Calendar hierarchy | ⚙️ |
| `Dim_Prescriber` | `dim_prescriber.parquet` + `prescriber_alignment.parquet` (+ `prescriber_name`, `decile_band`) | NPI | 🟦 + 🟧 territory/tier |
| `Dim_Product` | `dim_product.csv` | product | 🟦⚙️ |
| `Dim_Territory` | `dim_territory.csv` + `territory_quota_basis.csv` + `dim_manager.csv` (+ `district_manager`, `regional_director`, `quota_setting`) | territory; Geography hierarchy | 🟧 |
| `Dim_Rep` | `dim_rep.csv` | rep (no relationship to Dim_Territory) | 🟧 |
| `Dim_Plan` | `scenario_results.csv` (type = Plan) | plan toggle, disconnected | ⚙️ |
| `Dim_PayCurve`, `Dim_ShareGrid` (+ `band_label`), `Pay Curve Points` (+ `plan_name`), `Scenario_Results` | Phase 4 outputs | plan documentation, curve chart, scenario table | ⚙️🧮 |
| `Sec_UserAccess` | `sec_user_access.csv` + optional `data/local/sec_user_access_local.csv` (gitignored); emails lower-cased | RLS lookup, hidden | 🟧 |
| `Sim Threshold`, `Sim Accelerator`, `Sim Accelerator End`, `Sim Cap`, `Sim Attainment Weight` | DAX `GENERATESERIES` (integers ÷ 100) | what-if sliders | ⚙️ |
| `Sim Share Grid`, `Payout Band`, `Metric Selector` | DAX | grid choice, histogram bands, field parameter | ⚙️ |
| `_Measures` | DAX `ROW` | measure home table | ⚙️ |

Relationships (17, all many-to-one, single direction): Fact_Rx → Dim_Date / Dim_Prescriber / Dim_Product;
Fact_Rx_Annual → Dim_Date (year_start) / Dim_Prescriber / Dim_Product; Dim_Prescriber → Dim_Territory;
Fact_Quota → Dim_Territory / Dim_Date (quarter_start); Fact_Calls → Dim_Prescriber / Dim_Rep / Dim_Date;
Fact_Coverage → Dim_Territory / Dim_Date; Fact_Payout → Dim_Territory / Dim_Rep / Dim_Date (quarter_start).

### `powerbi/qa/expected_values.csv` 🧮
Expected value of each headline measure by page and filter context (`page`, `measure`, `context`, `expected`,
`format`), generated by `scripts/05b_expected_values.py` for checking visuals in Desktop.

### `powerbi/qa/expected_values_rls.csv` 🧮
One row per RLS scope (national, 4 regions, 12 districts): `role`, `scope_id`, `scope_name`, `example_user` (fictional),
`territories_visible`, `reps_visible`, `respivra_trx_2024`, `market_trx_2024`, `respivra_share_2024`, `attainment`,
`ic_payout_2024_plan`, `ic_budget`, `spend_vs_budget`. Regions and districts each sum to the national row.
