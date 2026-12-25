# Pharma Sales Incentive Compensation Analytics (Power BI)

> Year-end review of a pharma sales force's 2024 incentive compensation plan, and a data-driven
> recommendation for the 2025 plan. Built on real CMS Medicare Part D prescribing data with a
> seeded synthetic sales-force layer.

**Status:** 🚧 In progress: Phases 1–5 (CMS extraction, cleaning, synthetic sales-force layer, payout engine, Power BI
semantic model) complete; report pages are being built in Power BI Desktop. Full README with model diagram, insights
and screenshots arrives in Phase 7.

## Business problem
Aerovant Pharma (fictional) sells **Respivra**, a once-daily triple-therapy COPD inhaler.
The VP of Sales and the IC team need answers to:
1. **Performance:** which regions, districts and reps underperform, and why?
2. **Pay-for-performance:** did payouts track results, and were quotas fair?
3. **Scenario:** how do threshold, accelerator, cap and weight changes affect IC cost?

## Data
- 🟦 **Real:** CMS Medicare Part D Prescribers by Provider and Drug, 2022–2024, filtered to a
  9-molecule respiratory maintenance-inhaler market basket.
- 🟧 **Synthetic (seeded):** territories, reps, quotas, monthly seasonality, call activity, payouts.

See [docs/assumptions.md](docs/assumptions.md) and [docs/data_dictionary.md](docs/data_dictionary.md).

## Reproduce
```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/01_extract_cms.py      # ~20 min, ~1.35M rows from the CMS API
.venv/bin/python scripts/01b_extract_provider_geo.py  # ~8 min, prescriber ZIP + urban/rural codes
.venv/bin/python scripts/02_clean_cms.py        # ~10 s, filters + model-ready tables
.venv/bin/python scripts/03_generate_synthetic.py  # ~5 s, territories, reps, quotas, calls (seeded)
.venv/bin/python scripts/04_calc_payouts.py     # ~3 s, IC payouts for current + proposed plans, scenarios
.venv/bin/python scripts/05_build_model.py      # ~3 s, validates + writes the Power BI model (PBIP/TMDL)
.venv/bin/python scripts/05b_expected_values.py # ~2 s, DAX reconciliation + expected values for QA
```
Then open the model in Power BI Desktop: see [powerbi/README.md](powerbi/README.md).
