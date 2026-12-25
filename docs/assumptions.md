# Assumptions & Methodology Log

This file records every assumption, filter and synthetic-data rule used in the project.
It is the single source of truth for the **Methodology** page of the Power BI report.

**Legend:** 🟦 Real (public CMS data) · 🟧 Synthetic (generated, seeded) · ⚙️ Design decision

---

## 0. Scenario framing ⚙️
- **Aerovant Pharma** and its brand **Respivra** (once-daily triple-therapy COPD inhaler) are fictional.
- Respivra's prescription volume is a **proxy**: real CMS Medicare Part D claims for a marketed
  triple-therapy inhaler (fluticasone furoate / umeclidinium / vilanterol). The proxy brand's
  real name appears only in gitignored raw files and in `scripts/config.py`; all processed data
  and report outputs use "Respivra".
- Competitor products keep their real names (they are market context, not the fictional brand).
- Reproducibility seed for all synthetic data: `RANDOM_SEED = 20241231` (`scripts/config.py`).

---

## 1. Phase 1: Extraction decisions 🟦⚙️

### 1.1 Source
| Item | Value |
|---|---|
| Dataset | CMS *Medicare Part D Prescribers – by Provider and Drug* |
| Data years | 2022, 2023, 2024 (calendar years of service) |
| Access | data.cms.gov Data API (`/data-api/v1/dataset/<uuid>/data`), server-side filtered |
| Dataset UUIDs | 2022 `b101b457-…`, 2023 `e54db557-…`, 2024 `9552739e-…` (full IDs in `config.py`) |
| Grain | One row per prescriber NPI × brand name × generic name × year |
| Audit trail | `data/extract_manifest.json`: row counts, checksums, profiles per year |

### 1.2 Market basket (respiratory maintenance inhalers)
Filtered on the **exact** CMS `Gnrc_Name` string (CMS truncates long generic names). Every
product sharing a basket molecule is pulled: originator brands, branded generics and
unbranded generics.

| CMS `Gnrc_Name` | Class | Products seen in data |
|---|---|---|
| Fluticasone/Umeclidin/Vilanter | Triple | **Respivra (proxy)** |
| Budesonide/Glycopyr/Formoterol | Triple | Breztri Aerosphere |
| Umeclidinium Brm/Vilanterol Tr | LAMA/LABA | Anoro Ellipta |
| Tiotropium Br/Olodaterol Hcl | LAMA/LABA | Stiolto Respimat |
| Glycopyrrolate/Formoterol Fum | LAMA/LABA | Bevespi Aerosphere |
| Fluticasone/Vilanterol | ICS/LABA | Breo Ellipta, generic fluticasone-vilanterol |
| Budesonide/Formoterol Fumarate | ICS/LABA | Symbicort, Breyna, generic budesonide-formoterol |
| Fluticasone Propion/Salmeterol | ICS/LABA | Advair Diskus, Advair HFA, Wixela Inhub, AirDuo RespiClick/Digihaler (negligible), generic fluticasone-salmeterol (incl. HFA) |
| Mometasone/Formoterol | ICS/LABA | Dulera |

Decisions:
- **Bevespi Aerosphere added** (not in the original brief) after data validation: it is a LAMA/LABA
  maintenance inhaler and belongs in the competitive class view. Volume is small (~3K rows/yr).
- **Generics and branded generics are kept.** Each product also carries a `molecule_family`
  so share can be reported by brand *or* by molecule. Dropping generics would overstate
  Respivra's share of the real market.
- Single-agent bronchodilators (e.g., tiotropium alone, salmeterol alone) and rescue inhalers are
  **out of scope**; the basket is fixed-dose combination maintenance therapy.
- Market share = Respivra TRx ÷ basket TRx (all 9 molecules), unless a page states otherwise.

### 1.3 Scope kept at extraction (filtered in Phase 2)
- **All specialties and all geographies are extracted**, so Phase 2 can measure and report the
  volume removed by the specialty and state filters.
- Phase 2 target specialties (exact `Prscrbr_Type` → report group):
  - Pulmonology: Pulmonary Disease, Critical Care (Intensivists)
  - Primary Care: Internal Medicine, Family Practice, Family Medicine, General Practice, Geriatric Medicine
  - NP/PA: Nurse Practitioner, Physician Assistant
  - Allergy/Immunology: `Allergy/ Immunology` (CMS spelling includes a space)
- Phase 2 geography: 50 states + DC; territories, armed-forces codes, foreign and blank states dropped.

### 1.4 Metric definitions 🟦
- **TRx** = `Tot_Clms`: count of Part D claims, *including refills*. This is the closest public
  analogue to total prescriptions (TRx) and is used as the IC volume metric.
- **30-day fills** = `Tot_30day_Fills` (claims standardised to 30-day supply); used as a
  sensitivity check because 90-day fills undercount in raw claims.
- **Drug cost** = `Tot_Drug_Cst`: gross drug cost (ingredient + dispensing fee + tax), *before*
  rebates. Not a net-revenue figure.
- **NRx is not available** in CMS data. The comp plan uses TRx only.

### 1.5 Known limitations of CMS data (state these on the Methodology page) 🟦
1. **Suppression (<11 rule):** a prescriber × drug row is published only if it has ≥ 11 claims, and
   prescribers with < 11 total Part D claims are absent. Low-volume prescribing is therefore
   missing, which understates the long tail and the total market slightly.
2. `Tot_Benes` and GE65 fields are blank when a count is 1–10 (suppressed). Never sum `Tot_Benes`
   without handling blanks.
3. **Medicare Part D only**: excludes commercial, Medicaid, cash and Medicare Advantage claims
   outside Part D. COPD skews 65+, so Part D is a reasonable but partial view of demand.
4. **Annual grain only**: CMS publishes yearly totals. Monthly and quarterly figures in the
   model are synthetic allocations (Phase 3) that reconcile to the CMS annual totals.
5. Prescriber specialty (`Prscrbr_Type`) is CMS-derived (claims or NPPES) and can differ across years
   for the same NPI. Phase 2 uses the most recent year's value per NPI.
6. Prescriber location is the practice address CMS reports for the year. Prescribers who move
   between states are aligned using the most recent year.

### 1.6 Extraction results (run 2026-12-24) 🟦
All validation checks passed for every year: row count equals the API's filtered count, no duplicate
NPI × product keys, every row in the basket, no blank `Tot_Clms`.

| Year | Basket rows | Prescribers | Basket TRx | Respivra TRx | Respivra share (all specialties, all geos) |
|---|---:|---:|---:|---:|---:|
| 2022 | 427,282 | 156,650 | 14,056,790 | 3,515,422 | 25.01% |
| 2023 | 445,806 | 161,894 | 15,094,114 | 4,532,469 | 30.03% |
| 2024 | 473,583 | 165,362 | 16,374,456 | 5,725,949 | 34.97% |

Observations to carry into later phases:
- Respivra is the growing market leader (+10 share points over two years), so the IC story is
  about *uneven* growth across geographies, not a declining brand.
- 2024 shows a large Symbicort → generic budesonide-formoterol / Breyna shift and Advair Diskus →
  generic fluticasone-salmeterol shift. This supports reporting share by molecule as well as by brand.
- Non-US codes present in raw (dropped in Phase 2): AE, AP, GU, MP, PR, VI, XX, ZZ.
- Target specialties (incl. variants) cover ~97.5% of basket rows; Hospitalist, Emergency Medicine,
  Cardiology and trainees make up the remainder.

---

## 2. Phase 2: Cleaning rules ⚙️
Script: `scripts/02_clean_cms.py` · Log: `data/processed/cleaning_log.json`

### 2.1 Rules
1. **Input integrity.** Raw files must match the Phase 1 manifest (SHA-256 and row count), or the run stops.
2. **One set of attributes per prescriber.** Name, city, state, specialty and specialty source come from the
   **most recent year** the NPI appears and apply to all three years. Reason: a stable universe for YoY
   comparisons, and each prescriber maps to exactly one territory in Phase 3. About 2.6K NPIs changed
   specialty and 3.2K changed state between 2022 and 2024. Within a single year, attributes never conflict.
3. **Geography filter.** Keep NPIs whose latest state is one of the 50 states or DC.
4. **Specialty filter.** Keep NPIs whose latest specialty is a target specialty (§1.3), mapped to 4 groups:
   Primary Care, NP/PA, Pulmonology, Allergy/Immunology. CMS's `Allergy/ Immunology` is displayed as
   `Allergy/Immunology`.
5. **Products.** Each CMS brand maps to a report-facing product in `config.PRODUCT_CATALOG`, tagged with a
   product type (Brand / Branded generic / Generic), molecule family, therapeutic class and competitive
   segment. The proxy brand becomes **Respivra**. A brand missing from the catalog stops the run.
6. **Practice ZIP and RUCA.** Taken from CMS *by Provider* for the prescriber's attribute year (fallback:
   another year). CMS serves some ZIPs as numbers, which drops leading zeros (`04096` → `4096`) for New
   England and NJ, so 3–4-digit ZIPs are zero-padded back to 5 digits. Coverage after the fix: 100% of
   the universe, and the ZIP's state agrees with the drug file for every NPI. RUCA codes are grouped as
   Metropolitan (1–3), Micropolitan (4–6), Small town (7–9) and Rural (10).
7. **Prescriber deciles (2024).** Volume-based on **market (basket) TRx**: rank writers from lowest to highest,
   take the cumulative share of volume, decile = ⌈share × 10⌉. Decile 10 = the 778 highest writers, who
   together account for ~10% of 2024 TRx. **Decile 0** = prescribers in the universe with no 2024 TRx
   (48,100 NPIs that last appeared in 2022 or 2023).
8. **Dropped fields.** GE65 (age 65+) fields are not carried forward. `Tot_Benes` is kept but is **blank
   (suppressed, 1–10) in ~80% of rows**, so it is never used in KPIs. `benes_suppressed` flags those rows.
9. **Proxy check.** The run fails if the proxy brand's real name appears anywhere in the processed outputs.

### 2.2 Filter waterfall (market TRx)
| Step | 2022 | 2023 | 2024 |
|---|---:|---:|---:|
| 0. Raw basket extract | 14,056,790 | 15,094,114 | 16,374,456 |
| 1. Keep 50 states + DC | 13,863,294 | 14,886,480 | 16,158,649 |
| 2. Keep target specialties | **13,603,099** | **14,608,662** | **15,863,321** |
| Kept | 96.8% | 96.8% | 96.9% |
| **Respivra share (final universe)** | **25.29%** | **30.33%** | **35.22%** |

What the filters drop (3-year TRx):
- **Geography:** Puerto Rico makes up almost all of it (612K TRx), plus small amounts from GU, VI, AE, AP, MP and unknown codes (XX, ZZ).
- **Specialty:** mainly Hospitalist (149K), Emergency Medicine (109K), Cardiology (99K), Sleep Medicine (81K),
  Pediatrics (56K) and trainees (50K). These are low-volume or non-call-point specialties for a COPD maintenance brand.

### 2.3 Validation (all passed)
- Fact TRx per year equals the waterfall's final step, and an independent recount from the raw CSVs matches exactly.
- `year × npi × product_id` is unique; every fact NPI and product exists in its dimension.
- All states are US/DC; every specialty is mapped; deciles 1–10 each hold 10.0% (±0.1%) of volume.
- Exactly one product has `is_our_brand = True`; no proxy name appears in the outputs.

### 2.4 Outputs
| File | Rows | Grain |
|---|---:|---|
| `fact_rx_annual.parquet` | 1,302,959 | year × prescriber × product |
| `dim_prescriber.parquet` | 206,166 | prescriber (NPI) |
| `dim_product.csv` | 18 | product |

## 3. Phase 3: Synthetic data rules 🟧
Script: `scripts/03_generate_synthetic.py` · Log: `data/synthetic/synthetic_log.json` ·
Seed: `20241231`. Each component draws from its own random stream
(`SeedSequence(seed).spawn`), so changing one step never shifts another. Names come from Faker
(version pinned in `requirements.txt`). Emails use the reserved `aerovant.example` domain.

**Everything in `data/synthetic/` is fictional**, except that the monthly Rx tables are allocations
of real CMS annual totals and reconcile to them exactly.

### 3.1 Territory alignment (ZIP-based)
- **Source of ZIPs (real):** practice ZIP5 and RUCA code from CMS *Part D Prescribers – by Provider*
  (`scripts/01b_extract_provider_geo.py`), taken from the prescriber's attribute year.
- **Hierarchy:** 4 regions → 12 districts → 120 territories. Districts are contiguous groups of states
  (`config.REGIONS`). New York is split at ZIP3 120: NYC metro and Long Island go with NJ, upstate goes
  with New England. Louisiana and Arkansas sit in the West region's South Central district with TX and OK.
- **Territories per district** are set by largest remainder on district share of **2023 market TRx**,
  the prior-year data available when the 2024 alignment was built.
- **Cutting territories:** within a district, ZIP5s are ordered by state (in the listed neighbour order),
  then by ZIP code, and cut into equal-volume chunks (midpoint rule). Neighbouring ZIPs therefore stay
  together, and a territory can cross a state line inside its district (e.g., a VT/NH territory).
- Each ZIP takes the **majority state** of its prescribers, so no ZIP lands in two territories.
- Prescribers without a CMS ZIP get the most common ZIP of their city/state (`zip_imputed = True`).
- **Territory name** = the territory's highest-volume city + state, numbered if repeated.
- The 2024 alignment is applied to 2022–2023 history as well (a restated alignment, standard practice).

### 3.2 Roster
- 1 incumbent rep per territory. Tenure ~ Gamma(shape 2, scale 3) years, clipped to 0.4–25.
- **Base salary** = $92K + $2.2K × tenure years (capped at 15) + N(0, $4K), clipped to $90K–$135K and
  rounded to $500. **Target incentive** = $35,000 a year for every rep ($8,750 a quarter at 100%).
- **Vacancies:** 6 territories, each in a different district. The incumbent leaves on a random date
  between 2023-11-01 and 2024-09-30. A replacement starts 45–150 days later, or the seat stays open
  if that date falls after 2024-12-31.
- **New-hire ramp:** productivity is 50% in the first month and 75% in the second.
- Managers: 12 District Managers, 4 Regional Directors and 3 national users (VP Sales,
  Director Sales Ops & IC, IC Analyst).
- Roster history is modelled for the 2024 plan year only.

### 3.3 Monthly Rx split (2023 and 2024; 2022 stays annual)
For each CMS row (year × prescriber × product), monthly weights are:
`seasonality[m] × territory-product trend[t, p, m] × territory noise[t, m] (× vacancy dip, 2024 Respivra only)`.
- **Seasonality index** (Jan→Dec): 1.07, 0.98, 1.04, 0.99, 0.98, 0.94, 0.95, 0.97, 0.98, 1.03, 1.00, 1.07
  (winter peak, summer trough; mean 1.00).
- **Territory-product trend (Denton method):** for each territory × product (120 × 18 cells), the monthly
  path across **2022–2024 together** minimises month-to-month change, subject to each year's months summing
  to that territory's CMS annual total (additive first-difference Denton, a standard way to turn annual
  totals into a smooth monthly series). Months are floored at 5% of the year's average month, so steep
  declines never go negative. This keeps December → January continuous **at territory level**: national
  Respivra share moves from 33.3% to 33.9% between Dec-23 and Jan-24; the median territory moves 0.70 pts,
  in line with a normal month (0.52 pts); generic switches ramp smoothly.
  *History:* a first version shaped each year on its own (2.4-point national share jump at the year
  boundary). A second version smoothed only the national product trend; territories growing faster or
  slower than the nation then stepped up or down every January (median territory step 1.23 pts, 90th
  percentile 3.2), which added noise to Q1 quarter-over-quarter share change, the basis of component 2.
  Smoothing per territory fixed it (Phase 5 review).
- **Territory noise:** multiplicative N(1, 0.03) per territory × month, clipped to 0.85–1.15.
- **Vacancy dip (2024):** Respivra weight × (1 − 0.12 × uncovered share of the month). The annual total
  is unchanged; volume shifts away from vacant months, so vacancies show up in quarterly attainment.
- **Integer TRx** via multinomial draw (sums exactly to the annual CMS TRx). Fills and cost are allocated
  in proportion to monthly TRx using exact integer tenths and cents (largest remainder).
- Months with 0 TRx are not stored.

### 3.4 Quotas (2024, quarterly, Respivra TRx)
- **National goal** = 2023 Respivra TRx (aligned universe) × **1.22**.
- **Territory formula share** = 70% × territory share of 2023 Respivra TRx + 30% × territory share of
  2023 market TRx. This is a standard blend of history and potential: territories with low share and
  large markets get a stretch.
- **Quarterly phasing** = seasonality × in-year growth ramp at +22%, summed by quarter (same phasing
  for every territory). Integer quotas use largest remainder, so quarters sum to the annual quota
  and territories sum to the national goal.
- **Deliberately mis-set quotas (planted):** 8 territories, 4 set **15–25% too high** and 4 set
  **15–25% too low**, one of each per region, never in a vacancy territory. The rest of the goal is
  rebalanced across the other territories so the national goal holds. The answer key is in
  `data/synthetic/_answer_key.json`; it is **not** loaded into Power BI.
- `territory_quota_basis.csv` publishes the formula inputs, so the fairness analysis can compare
  each quota with its formula value.

### 3.5 Call activity (2024)
- **Call plan** from 2023 market TRx rank within the territory: **Tier A** top 30 (2 calls/month),
  **Tier B** next 50 (1/month), **Tier C** next 80 (1/quarter). Roughly 137 planned calls per rep per month.
- **Rep effort index** = 1 + 0.10 × z(territory 2024 Respivra growth) + N(0, 0.08), clipped to
  0.65–1.30. Effort is loosely correlated with real performance, **by construction**, because the sales
  are real and the calls are synthetic. **Planted exceptions:** 2 high-effort reps in bottom-quartile-growth
  territories (effort 1.20–1.25) and 2 low-effort reps in top-quartile territories (0.70–0.75).
- **Monthly calls** ~ Poisson(planned frequency × effort × ramp × month factor × days active share).
  Month factors: Jan 0.95, Jul/Aug 0.90, Nov 0.90, Dec 0.80 (holidays, PTO), Mar/Sep/Oct 1.05,
  otherwise 1.00. Each active rep also makes ~10 calls a month to non-target prescribers in the territory.
- Calls exist only for 2024, only by reps active that month, and only to prescribers in their own territory.

### 3.6 Security table
`sec_user_access.csv` maps each manager email to a role (National / Regional Director / District
Manager) and region or district. Phase 6 adds the owner's real Power BI login through a local,
gitignored file, so no real email is committed.

### 3.7 Results (all 22 checks passed; two runs give byte-identical files)
| Item | Result |
|---|---|
| Territories per district | D01 11 · D02 8 · D03 9 · D04 9 · D05 10 · D06 10 · D07 12 · D08 9 · D09 11 · D10 12 · D11 10 · D12 9 |
| Territory 2023 market TRx | min 108,450 · mean 121,739 · max 132,328 (CV 4%) |
| ZIP coverage | 100% of prescribers have a CMS ZIP (0 imputed); 15,772 ZIP5s aligned |
| Reps | 125 (120 seats + 5 replacements); 6 vacancies, 1 still open at year end |
| Base salary | mean $110.1K |
| 2024 national goal | 5,405,746 TRx; actual 5,586,384 → **national attainment 103.3%** |
| Quarterly quota phasing | Q1 23.9% · Q2 23.6% · Q3 24.7% · Q4 27.8% |
| Attainment range | quarterly 80%–142%; **no territory below the 75% threshold for the year** |
| Calls | 139 per rep per month on average; 93% to Tier A–C targets; corr(calls, attainment) = 0.16 |
| Monthly Rx rows | 2023: 4,186,225 · 2024: 4,437,577 (TRx reconciles exactly to CMS annual) |
| Year-boundary continuity | Median territory Respivra share step Dec-23 → Jan-24 0.70 pts vs 0.52 pts in other months (check: ≤ 1.5×) |

**Early signals for the IC review** (to be confirmed in Phases 4–5):
- The 8 planted quotas sit in the extreme tails of attainment: the high ones fall in the bottom 10%, the low ones in the top 2%.
- Nearly every rep clears the 75% threshold, which questions whether the current threshold does anything.
- Vacancies show up as mild dips in the vacant quarter (e.g., D09-T10, open from September, falls from 105% in Q3 to 95% in Q4; D07-T02, vacant Feb–Jun, dips to 98% in Q2). *An earlier version of this note quoted 87% for a Q1 example; that figure was wrong.*
- The national quota is soft (+22% goal vs +26% actual growth), so IC spend will run above target.

## 4. Phase 4: Compensation plan logic ⚙️
Script: `scripts/04_calc_payouts.py` · Log: `data/synthetic/payout_log.json` · Plans: `config.IC_PLANS`.
These Python results are the **audit copy**: the DAX measures in Phase 5 must reconcile to `fact_payout.csv`.

### 4.1 Plan mechanics (2024 Current Plan)
| Element | Rule |
|---|---|
| Pay mix | Base salary (mean $110K) + $35,000 target incentive, paid quarterly ($8,750 at 100%) |
| Component 1: 75% | Respivra TRx ÷ quarterly territory quota = **attainment** → payout curve |
| Curve | < 75% → 0 · 75% → 50% · rises to 100% at 100% (2× slope) · 2× from 100–125% (→150%) · 1× from 125–150% (→175%) · 1× above 150% until the cap |
| Component 2: 25% | Territory Respivra share this quarter − last quarter (percentage points) → grid |
| Share grid (set from 2023 trend) | < 0 → 0% · 0–0.5 → 50% · 0.5–1.0 → 75% · **1.0–1.5 → 100%** · 1.5–2.0 → 125% · 2.0–3.0 → 150% · ≥ 3.0 → 200% |
| Total | 0.75 × curve + 0.25 × grid, **capped at 200%** |
| Proration | Days in seat ÷ days in quarter; the rep is paid on full-quarter territory results |
| Leavers | Leave before quarter end → forfeit that quarter |
| New hires | Prorated from start date; no guarantee |
| IC budget | 120 seats × $35,000 = **$4.2M** (vacancies count as savings) |
| Rounding | Prorated target and payouts rounded to cents, **half away from zero** (payroll convention; same as DAX `ROUND`). Changed in Phase 5 from numpy's half-to-even, which moved two proposed-plan payouts on exact half-cent ties ($1,640.625) by 1¢; 2024-plan results are unchanged |
| "Fair" payout | The same calculation against the formula quota (§3.4, no deliberate mis-setting); `over_under_paid` = actual − fair |

**Why the share grid is centred on +1.0–1.5 pts:** a plan designer setting the 2024 grid in late 2023 would use
2023 experience (Respivra share rose ~1.5 pts a quarter). In 2024, share growth slowed as the brand matured
(median territory change +1.52 → +0.83 → +0.43 → +0.11 pts in Q1–Q4).

### 4.2 2024 results (actual plan on 2024 data)
| KPI | Value |
|---|---|
| IC spend | **$4.06M = 96.7% of budget** (98.0% of the filled-seat target pool) |
| National attainment | 103.3% |
| Rep-quarters paid | **100%**; **0%** below threshold; 0% at cap |
| Payout % of target | p10 75% · median 97% · p90 123% |
| Component 2 average, Q1→Q4 | 116% → 80% → 61% → 37% |
| Corr(attainment, payout) | 0.85 |
| Top-quartile ÷ bottom-quartile rep pay | **1.41×** |
| Mis-set quotas | 4 over-quota'd reps underpaid $8.0K–10.6K each; 4 under-quota'd reps overpaid $11.6K–14.8K each. Every other territory is within $19 of fair |
| Forfeited by leavers | $15.0K |
| IC cost per Respivra TRx | $0.73 (all 2024 Respivra TRx, vacant territory-quarters included; proposed plan $0.77) |

**Diagnosis:** (1) the 75% threshold never binds, so everyone gets paid; (2) the plan barely separates top from
bottom performers; (3) the QoQ share metric pays by calendar, not by performance, because it shrinks as the brand
matures; (4) eight quotas move about $91K of pay to the wrong people ($52.5K overpaid, $38.9K underpaid). Spend landed under budget only because
component 2 under-paid, which offset the soft quota.

### 4.3 Proposed 2025 Plan (chosen after the scenario runs)
| Element | 2024 | Proposed 2025 | Why |
|---|---|---|---|
| Threshold | 75% (50% payout) | **90%** (50% payout) | 2024 threshold never binds |
| Accelerator | 2× from 100–125% | **3× from 100–120%** | Reward over-achievement more steeply |
| Decelerator / cap | 1× to 150%, cap 200% | unchanged | No rep-quarter got near the cap (a 175% cap changes nothing) |
| Weights | 75 / 25 | **85 / 15** | Reduce reliance on a volatile metric |
| Share grid | 100% at +1.0–1.5 pts | **100% at +0.25–0.75 pts** (mature-brand grid) | Fit the slowing share growth of a maturing brand |
| Quota setting | 70/30 formula with manual overrides | **Formula only; overrides need IC committee sign-off and a documented reason** | Mis-set quotas cost more under a steeper curve |

On 2024 data, the proposed plan spends **$4.32M (102.8% of budget)**, raises top-vs-bottom pay to **2.07×** and
corr(attainment, payout) to **0.91**, and puts 5.5% of rep-quarters below threshold. Component 2 averages
153% → 118% → 98% → 76%. **Caveat:** a steeper curve magnifies quota errors (underpayment from the mis-set quotas
rises from $39K to $110K; total pay moved doubles from $91K to $186K), so the curve change only works together with the quota-governance change.

### 4.4 Scenarios tested (2024 data; `scenario_results.csv`)
| Scenario | Spend vs budget | Top/bottom pay | Corr | % below threshold |
|---|---:|---:|---:|---:|
| 2024 Current | 96.7% | 1.41× | 0.85 | 0.0% |
| S1 Threshold 85% | 94.5% | 1.56× | 0.87 | 0.8% |
| S2 Threshold 90% | 90.8% | 1.89× | 0.85 | 5.5% |
| S3 Accelerator 3× to 120% | 100.2% | 1.52× | 0.88 | 0.0% |
| S4 Weights 90/10 | 101.6% | 1.45× | 0.97 | 0.0% |
| S5 100% TRx | 104.8% | 1.47× | 1.00 | 0.0% |
| S6 Cap 175% | 96.7% | 1.41× | 0.85 | 0.0% |
| **Proposed 2025** | **102.8%** | **2.07×** | **0.91** | **5.5%** |

### 4.5 Validation (all passed)
- The component-1 curve is implemented twice (piecewise formula and interpolation over its vertices); both agree at
  5,000 probe points, and 10 spot values match the plan document.
- Share-grid band edges are tested on both sides; payout % stays within [0, cap]; proration per territory-quarter ≤ 1.
- Forfeits apply only to leavers; payout = target × proration × payout % recomputes for every row.
- **Independent hand calculations** from the monthly Rx and quota files match the engine to the cent for a normal rep,
  a high and a low mis-set quota, and a mid-quarter replacement (12% proration).

---

## 5. Phase 5: Power BI model and DAX ⚙️
Scripts: `scripts/05_build_model.py` (model build and validation) · `scripts/05b_expected_values.py` (reconciliation kit).
Guide: `powerbi/README.md` · Report spec: `powerbi/report_spec.md`.

### 5.1 Model design decisions
| Decision | Rule and reason |
|---|---|
| Format | PBIP with a TMDL semantic model, generated from a Python spec plus `powerbi/dax/measures.dax` (the source of truth). Text files make the model reviewable in git; the generator validates before writing |
| Grain | Monthly Rx for 2023–24 (`Fact_Rx`); annual CMS for 2022–24 (`Fact_Rx_Annual`, joined to 1 January, so use it with `Dim_Date[year]` only) |
| Geography path | Fact_Rx → Dim_Prescriber → Dim_Territory (snowflake through the prescriber's alignment). `Dim_Rep` is not related to `Dim_Territory`, which avoids a second path from `Fact_Calls`; RLS filters both tables |
| Keys | NPI loaded as a whole number (faster joins than text) |
| Attainment | Respivra TRx (plan year) ÷ quota; blank at month level because quotas are quarterly |
| Market | All 18 basket products, ignoring product filters (`REMOVEFILTERS(Dim_Product)`) |
| IC budget measure | 120 seats × $8,750 × quarters in context. Meant for territory, district or region contexts; vacancies count as savings |
| Quota-setting effect | Shown gross: `Overpaid $` and `Underpaid $` (and their sum, `Misallocated Pay $`), because the net figure (+$13K in 2024) hides about $91K of pay moved in both directions |
| Threshold impact | `% Rep-Quarters Below Threshold` (0% for 2024, 5.5% proposed) rather than % reps earning, which is 100% under both plans because the share component still pays below threshold |
| Plan toggle | `Dim_Plan` is disconnected; payout measures read `[Selected Plan ID]` (default: 2024 Current Plan); the bookmarks set the slicer |
| Simulator | Recalculates each eligible rep-quarter from Fact_Payout inputs: attainment = respivra_trx ÷ quota_trx (exact integers), stored share change, prorated target. Fixed elements: 50% payout at threshold, 1× decelerator to 150%, 1× after it, total cap = curve cap. Slider values are integers ÷ 100, so they equal the decimal literals exactly |
| Curve chart | `Sim Curve Payout %` repeats the curve formula on `Pay Curve Points`, so cross-filtering the chart cannot change spend figures |
| High-potential, low-share | Decile 8–10 (top 30% of market volume) and Respivra share below ¾ of the benchmark (about 26% nationally; benchmark = national share, or the viewer's RLS scope). Half the benchmark left only 153 prescribers; ¾ gives 542 with 96K opportunity TRx |
| Opportunity TRx | Precomputed per prescriber in Phase 2: max(0, market × national share − Respivra) |
| Pareto | Respivra writers bucketed into top-N% (1–100) in Phase 2; the measure accumulates down the buckets |
| RLS | Dynamic: `LOWER(USERPRINCIPALNAME())` matched against `Sec_UserAccess`; roles National / Regional Director / District Manager. Real logins live only in the gitignored `data/local/sec_user_access_local.csv` |
| Theme | Validated categorical palette (8 slots, fixed order, Respivra = blue slot 1); no failures, contrast WARN on slots 2–5, so those charts carry data labels |

### 5.2 Validation (all passed)
- **Model build (13 checks):** every source column exists and its type is compatible; all 17 relationship keys are unique on the one side and fully contained on the many side, with no blank keys; a single filter path between every pair of tables; every DAX reference resolves; no circular measures; brackets balance; every measure has a description and folder; field-parameter measures exist; every region and district has an RLS user; no proxy brand name in the model; tab indentation.
- **Reconciliation kit (10 checks):** a Python transcription of the simulator DAX reproduces `fact_payout.csv` to the cent for both plans (0 rows differ) and reproduces all six scenario totals. The simulator curve equals the stored 2024 curve points. Monthly TRx equals CMS annual TRx for 2023–24.
- **In Desktop:** the hidden QA page shows the same checks live (`9 Reconciliation` folder, `[Recon Status]`). `powerbi/qa/expected_values.csv` lists 54 headline values to compare visuals against.

---

## 6. Phase 6: Row-level security and publishing ⚙️
Guide: `powerbi/publish_guide.md` · Expected numbers per scope: `powerbi/qa/expected_values_rls.csv`.

| Decision | Rule and reason |
|---|---|
| Roles | National (no filter), Regional Director (region), District Manager (district); dynamic on `LOWER(USERPRINCIPALNAME())` against `Sec_UserAccess`, filtering `Dim_Territory` and `Dim_Rep` (facts follow through relationships) |
| Unmapped sign-ins | See no data in RD/DM roles; the `[Viewer Scope]` card says what the viewer is entitled to |
| Not filtered by design | `Scenario_Results` (national pre-computed scenarios) and the stored pay curves |
| Real logins | Only in the gitignored `data/local/sec_user_access_local.csv`, appended at refresh; never committed |
| Refresh | One-time import; no scheduled refresh (the 2024 review is a fixed snapshot and the data folder is local) |
| Public access | *Publish to web* does not support RLS, so a separate copy without roles and without `Sec_UserAccess` is published for the public link; fallback is screenshots plus a walkthrough video if the tenant blocks public links |
| Owner testing | RLS does not apply to workspace Admin/Member/Contributor; the owner tests with *Test as role* in the Service and *View as* in Desktop |

Validation: per-scope expected values are generated for all 16 scopes, and regions and districts each add up exactly to the
national totals (check `rls_scopes_partition_national_totals`).
