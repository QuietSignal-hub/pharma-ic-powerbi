"""
Shared configuration for the Pharma IC Analytics pipeline.

Every value here was validated against the live CMS data on 2026-12-24
(see docs/assumptions.md, "Phase 1 – Extraction decisions").
Change values here, never inline in the scripts.
"""
from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
ROOT = Path(__file__).resolve().parents[1]
DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"
DATA_SYNTHETIC = ROOT / "data" / "synthetic"
DOCS = ROOT / "docs"
EXTRACT_MANIFEST = ROOT / "data" / "extract_manifest.json"  # committed to git

# --------------------------------------------------------------------------- #
# Reproducibility
# --------------------------------------------------------------------------- #
RANDOM_SEED = 20241231

# --------------------------------------------------------------------------- #
# CMS source: Medicare Part D Prescribers – by Provider and Drug
# Dataset UUIDs come from the CMS catalog https://data.cms.gov/data.json
# (titles "Medicare Part D Prescribers - by Provider and Drug : <year>").
# --------------------------------------------------------------------------- #
CMS_API_BASE = "https://data.cms.gov/data-api/v1/dataset"
CMS_CATALOG_URL = "https://data.cms.gov/data.json"
CMS_DATASET_TITLE = "Medicare Part D Prescribers - by Provider and Drug"

CMS_DATASETS = {
    2022: {
        "uuid": "b101b457-ffa4-49bb-8fd9-27c1266086e2",
        "source_file": "MUP_DPR_RY24_P04_V10_DY22_NPIBN.csv",
    },
    2023: {
        "uuid": "e54db557-cd82-4e91-a0fe-61aad5865d69",
        "source_file": "MUP_DPR_RY25_P04_V10_DY23_NPIBN.csv",
    },
    2024: {
        "uuid": "9552739e-3d05-4c1b-8eff-ecabf391e2e5",
        "source_file": "MUP_DPR_RY26_P04_V10_DY24_NPIBN.csv",
    },
}

# Exact column order the CMS API returns (checked for all three years).
# The extractor fails if the live schema differs.
CMS_EXPECTED_COLUMNS = [
    "Prscrbr_NPI", "Prscrbr_Last_Org_Name", "Prscrbr_First_Name",
    "Prscrbr_City", "Prscrbr_State_Abrvtn", "Prscrbr_State_FIPS",
    "Prscrbr_Type", "Prscrbr_Type_Src", "Brnd_Name", "Gnrc_Name",
    "Tot_Clms", "Tot_30day_Fills", "Tot_Day_Suply", "Tot_Drug_Cst", "Tot_Benes",
    "GE65_Sprsn_Flag", "GE65_Tot_Clms", "GE65_Tot_30day_Fills",
    "GE65_Tot_Drug_Cst", "GE65_Tot_Day_Suply", "GE65_Bene_Sprsn_Flag",
    "GE65_Tot_Benes",
]

# Natural key of one CMS row: one prescriber x one product (brand + generic).
CMS_ROW_KEY = ["Prscrbr_NPI", "Brnd_Name", "Gnrc_Name"]

# --------------------------------------------------------------------------- #
# Market basket: respiratory maintenance inhalers (COPD-relevant)
# Keyed on the EXACT CMS `Gnrc_Name` string (CMS truncates long names).
# Extraction pulls every brand/generic product sharing these molecules, so
# branded generics (Wixela, Breyna) and unbranded generics come along and are
# rolled up by `molecule_family`.
# --------------------------------------------------------------------------- #
MARKET_BASKET = {
    # ---- Triple therapy (ICS/LAMA/LABA) ----
    "Fluticasone/Umeclidin/Vilanter": {
        "therapeutic_class": "Triple (ICS/LAMA/LABA)",
        "molecule_family": "Fluticasone furoate / umeclidinium / vilanterol",
    },
    "Budesonide/Glycopyr/Formoterol": {
        "therapeutic_class": "Triple (ICS/LAMA/LABA)",
        "molecule_family": "Budesonide / glycopyrrolate / formoterol",
    },
    # ---- LAMA/LABA ----
    "Umeclidinium Brm/Vilanterol Tr": {
        "therapeutic_class": "LAMA/LABA",
        "molecule_family": "Umeclidinium / vilanterol",
    },
    "Tiotropium Br/Olodaterol Hcl": {
        "therapeutic_class": "LAMA/LABA",
        "molecule_family": "Tiotropium / olodaterol",
    },
    "Glycopyrrolate/Formoterol Fum": {  # Bevespi – added after data validation
        "therapeutic_class": "LAMA/LABA",
        "molecule_family": "Glycopyrrolate / formoterol",
    },
    # ---- ICS/LABA ----
    "Fluticasone/Vilanterol": {
        "therapeutic_class": "ICS/LABA",
        "molecule_family": "Fluticasone furoate / vilanterol",
    },
    "Budesonide/Formoterol Fumarate": {
        "therapeutic_class": "ICS/LABA",
        "molecule_family": "Budesonide / formoterol",
    },
    "Fluticasone Propion/Salmeterol": {
        "therapeutic_class": "ICS/LABA",
        "molecule_family": "Fluticasone propionate / salmeterol",
    },
    "Mometasone/Formoterol": {
        "therapeutic_class": "ICS/LABA",
        "molecule_family": "Mometasone / formoterol",
    },
}
BASKET_GENERIC_NAMES = list(MARKET_BASKET)

# The proxy brand. Only Phase 2+ uses this; raw files keep CMS names untouched.
PROXY_BRAND_CMS_NAME = "Trelegy Ellipta"
OUR_BRAND = "Respivra"
OUR_COMPANY = "Aerovant Pharma"

# --------------------------------------------------------------------------- #
# Target specialties (exact CMS `Prscrbr_Type` strings; note the space in
# "Allergy/ Immunology"). Brief's 6 plus close variants. Applied in Phase 2.
# --------------------------------------------------------------------------- #
TARGET_SPECIALTIES = {
    # CMS Prscrbr_Type            -> specialty group used in the report
    "Pulmonary Disease":            "Pulmonology",
    "Critical Care (Intensivists)": "Pulmonology",
    "Internal Medicine":            "Primary Care",
    "Family Practice":              "Primary Care",
    "Family Medicine":              "Primary Care",
    "General Practice":             "Primary Care",
    "Geriatric Medicine":           "Primary Care",
    "Nurse Practitioner":           "NP/PA",
    "Physician Assistant":          "NP/PA",
    "Allergy/ Immunology":          "Allergy/Immunology",
    "Allergy/Immunology":           "Allergy/Immunology",  # defensive variant
}

# --------------------------------------------------------------------------- #
# Geography: 50 states + DC (territories / foreign / unknown dropped in Phase 2)
# --------------------------------------------------------------------------- #
US_STATES_DC = [
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI",
    "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN",
    "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH",
    "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA",
    "WV", "WI", "WY",
]

# --------------------------------------------------------------------------- #
# Product catalog: every CMS `Brnd_Name` seen in the basket (2022-2024).
# CMS brand -> (report-facing product name, product type).
# Phase 2 fails loudly on any brand missing here, so new products get reviewed.
#   Brand           = originator / NDA-branded product
#   Branded generic = generic sold under its own brand name
#   Generic         = unbranded generic (CMS reports the molecule as Brnd_Name)
# --------------------------------------------------------------------------- #
PRODUCT_CATALOG = {
    PROXY_BRAND_CMS_NAME:             (OUR_BRAND,                     "Brand"),
    "Breztri Aerosphere":             ("Breztri Aerosphere",          "Brand"),
    "Anoro Ellipta":                  ("Anoro Ellipta",               "Brand"),
    "Stiolto Respimat":               ("Stiolto Respimat",            "Brand"),
    "Bevespi Aerosphere":             ("Bevespi Aerosphere",          "Brand"),
    "Breo Ellipta":                   ("Breo Ellipta",                "Brand"),
    "Fluticasone-Vilanterol":         ("Fluticasone-Vilanterol",      "Generic"),
    "Symbicort":                      ("Symbicort",                   "Brand"),
    "Breyna":                         ("Breyna",                      "Branded generic"),
    "Budesonide-Formoterol Fumarate": ("Budesonide-Formoterol",       "Generic"),
    "Advair Diskus":                  ("Advair Diskus",               "Brand"),
    "Advair Hfa":                     ("Advair HFA",                  "Brand"),
    "Wixela Inhub":                   ("Wixela Inhub",                "Branded generic"),
    "Fluticasone-Salmeterol":         ("Fluticasone-Salmeterol",      "Generic"),
    "Fluticasone-Salmeterol Hfa":     ("Fluticasone-Salmeterol HFA",  "Generic"),
    "Airduo Respiclick":              ("AirDuo RespiClick",           "Brand"),
    "Airduo Digihaler":               ("AirDuo Digihaler",            "Brand"),
    "Dulera":                         ("Dulera",                      "Brand"),
}

# Display order of therapeutic classes (our brand's class first).
CLASS_ORDER = ["Triple (ICS/LAMA/LABA)", "LAMA/LABA", "ICS/LABA"]

# Prescriber deciles: volume-based on market (basket) TRx in this year.
DECILE_YEAR = 2024

# --------------------------------------------------------------------------- #
# CMS companion source: Part D Prescribers – by Provider (one row per NPI).
# Used only for practice ZIP5 and RUCA (urban/rural) code -> territory alignment.
# --------------------------------------------------------------------------- #
CMS_PROVIDER_DATASET_TITLE = "Medicare Part D Prescribers - by Provider"
CMS_PROVIDER_DATASETS = {
    2022: "adcdaca6-0c9c-485f-af21-1abc16104d6c",
    2023: "42888afe-3b85-4a61-a4ee-091f00bd62bc",
    2024: "14d8e8a9-7e9b-4370-a044-bf97c46b4b44",
}
CMS_PROVIDER_GEO_COLUMNS = [
    "Prscrbr_NPI", "Prscrbr_State_Abrvtn", "Prscrbr_Zip5", "Prscrbr_RUCA", "Prscrbr_RUCA_Desc",
]

# =========================================================================== #
# PHASE 3 – SYNTHETIC SALES FORCE (all values below are fictional design)
# =========================================================================== #
N_TERRITORIES = 120
ALIGNMENT_BASIS_YEAR = 2023      # alignment & call plans built on prior-year data
PLAN_YEAR = 2024
MONTHLY_YEARS = [2023, 2024]     # NPI-level monthly split; 2022 stays annual

# 4 regions -> 12 districts. Each district is an ordered list of geography
# "units": a state code, or (state, zip3_min, zip3_max) to split a state.
# Order matters: territories are cut from this sequence (states in listed
# order, ZIP5 ascending within a state), so neighbours are listed together.
REGIONS = {
    "R1": {"name": "Northeast", "districts": {
        "D01": ("New England & Upstate NY", ["ME", "NH", "VT", "MA", "RI", "CT", ("NY", 120, 999)]),
        "D02": ("Metro New York & NJ",      [("NY", 0, 119), "NJ"]),
        "D03": ("Mid-Atlantic",             ["DC", "MD", "DE", "PA"]),
    }},
    "R2": {"name": "Southeast", "districts": {
        "D04": ("Florida",                  ["FL"]),
        "D05": ("Carolinas & Virginias",    ["WV", "VA", "NC", "SC"]),
        "D06": ("Tennessee & Deep South",   ["TN", "GA", "AL", "MS"]),
    }},
    "R3": {"name": "Central", "districts": {
        "D07": ("Ohio Valley",              ["OH", "KY", "IN"]),
        "D08": ("Great Lakes",              ["MI", "WI", "MN"]),
        "D09": ("Heartland",                ["IL", "MO", "KS", "NE", "IA", "SD", "ND"]),
    }},
    "R4": {"name": "West", "districts": {
        "D10": ("South Central",            ["LA", "AR", "OK", "TX"]),
        "D11": ("California, Nevada & Hawaii", ["HI", "NV", "CA"]),
        "D12": ("Mountain & Northwest",     ["AK", "WA", "OR", "ID", "MT", "WY", "UT", "CO", "NM", "AZ"]),
    }},
}

# ---- Roster ---------------------------------------------------------------- #
EMAIL_DOMAIN = "aerovant.example"          # reserved .example TLD: never a real mailbox
TARGET_INCENTIVE_ANNUAL = 35_000           # paid quarterly ($8,750 at 100%)
BASE_SALARY = {"start": 97_000, "per_year_tenure": 2_200, "sd": 4_000, "min": 90_000, "max": 135_000}
TENURE_GAMMA = {"shape": 2.0, "scale": 3.0, "min_years": 0.4, "max_years": 25}
N_VACANCIES = 6                            # territories vacant for part of 2024
VACANCY_GAP_DAYS = (45, 150)               # days between departure and replacement start
NEW_HIRE_RAMP = [0.50, 0.75]               # productivity in month 1 and 2 after hire

# ---- Monthly split ------------------------------------------------------- #
# Respiratory seasonality index (Jan..Dec, mean = 1): winter peak, summer trough.
SEASONALITY = [1.07, 0.98, 1.04, 0.99, 0.98, 0.94, 0.95, 0.97, 0.98, 1.03, 1.00, 1.07]
TERRITORY_MONTH_NOISE_SD = 0.03            # territory x month multiplicative noise
DENTON_FLOOR = 0.05                        # min monthly level = 5% of the year's average month
VACANCY_RESPIVRA_DIP = 0.88                # Respivra monthly weight while a territory is vacant

# ---- Quotas -------------------------------------------------------------- #
QUOTA_GOAL_GROWTH = 0.22                   # national 2024 goal = 2023 Respivra TRx x 1.22
QUOTA_HISTORY_WEIGHT = 0.70                # blend: 70% territory history, 30% market potential
N_MISSET_HIGH, N_MISSET_LOW = 4, 4
MISSET_HIGH_RANGE = (1.15, 1.25)
MISSET_LOW_RANGE = (0.75, 0.85)

# ---- Call activity (2024) -------------------------------------------------- #
# Target tiers by rank of ALIGNMENT_BASIS_YEAR market TRx within territory.
CALL_TIERS = [("A", 30, 2.0), ("B", 50, 1.0), ("C", 80, 1 / 3)]   # (tier, n prescribers, calls/month)
NON_TARGET_CALLS_PER_MONTH = 10
CALL_MONTH_FACTOR = [0.95, 1.0, 1.05, 1.0, 1.0, 1.0, 0.90, 0.90, 1.05, 1.05, 0.90, 0.80]
EFFORT = {"growth_beta": 0.15, "noise_sd": 0.08, "min": 0.65, "max": 1.30}
N_EFFORT_EXCEPTIONS = 2                    # x2: busy-but-flat reps and efficient high-growth reps

# =========================================================================== #
# PHASE 4 – INCENTIVE COMPENSATION PLAN (design; mirrored in DAX)
# =========================================================================== #
IC_BUDGET_ANNUAL = N_TERRITORIES * TARGET_INCENTIVE_ANNUAL   # $4.2M: full headcount at 100% of target
INF = float("inf")

# Component 1 curve (attainment -> payout % of component target), piecewise linear:
#   < threshold           -> 0
#   threshold .. 100%     -> threshold_payout rising linearly to 100%
#   100% .. accel_end     -> slope accel_slope
#   accel_end .. decel_end-> slope decel_slope
#   > decel_end           -> slope post_decel_slope, until the cap
# Component 2 grid: share change (percentage points vs prior quarter) -> payout %.
# Total payout % = weighted sum, capped at total_cap.
IC_PLANS = {
    "2024_CURRENT": {
        "plan_name": "2024 Current Plan",
        "weights": {"attainment": 0.75, "share": 0.25},
        "curve": {"threshold": 0.75, "threshold_payout": 0.50, "accel_end": 1.25, "accel_slope": 2.0,
                  "decel_end": 1.50, "decel_slope": 1.0, "post_decel_slope": 1.0, "cap": 2.00},
        # Set before 2024 from the 2023 trend (~+1.5 share pts/quarter): 100% at +1.0 to +1.5 pts.
        "share_grid": [(-INF, 0.0, 0.00), (0.0, 0.5, 0.50), (0.5, 1.0, 0.75), (1.0, 1.5, 1.00),
                       (1.5, 2.0, 1.25), (2.0, 3.0, 1.50), (3.0, INF, 2.00)],
        "share_metric": "qoq",          # qoq = vs prior quarter
        "total_cap": 2.00,
    },
}

IC_PLANS["2025_PROPOSED"] = {
    "plan_name": "Proposed 2025 Plan",
    # Changes vs 2024 and why (docs/assumptions.md §4):
    #  - threshold 75% -> 90%: in 2024 no rep-quarter fell below 75%, so the threshold did nothing
    #  - accelerator 2x to 125% -> 3x to 120%: top-vs-bottom quartile pay was only 1.4x
    #  - weights 75/25 -> 85/15 and a grid recalibrated for a maturing brand: the QoQ share
    #    payout fell every quarter (110% -> 44%) as share growth slowed, regardless of rep effort
    "weights": {"attainment": 0.85, "share": 0.15},
    "curve": {"threshold": 0.90, "threshold_payout": 0.50, "accel_end": 1.20, "accel_slope": 3.0,
              "decel_end": 1.50, "decel_slope": 1.0, "post_decel_slope": 1.0, "cap": 2.00},
    "share_grid": [(-INF, -0.5, 0.00), (-0.5, 0.0, 0.50), (0.0, 0.25, 0.75), (0.25, 0.75, 1.00),
                   (0.75, 1.25, 1.25), (1.25, 2.0, 1.50), (2.0, INF, 2.00)],
    "share_metric": "qoq",
    "total_cap": 2.00,
}

# Single-lever scenarios on top of the 2024 plan (scenario_results.csv only; not in fact_payout).
IC_SCENARIOS = {
    "S1_THRESHOLD_85": {"plan_name": "S1: Threshold 85%", "curve": {"threshold": 0.85}},
    "S2_THRESHOLD_90": {"plan_name": "S2: Threshold 90%", "curve": {"threshold": 0.90}},
    "S3_ACCEL_3X": {"plan_name": "S3: Accelerator 3x to 120%", "curve": {"accel_slope": 3.0, "accel_end": 1.20}},
    "S4_WEIGHTS_90_10": {"plan_name": "S4: Weights 90/10", "weights": {"attainment": 0.90, "share": 0.10}},
    "S5_TRX_ONLY": {"plan_name": "S5: 100% TRx (no share)", "weights": {"attainment": 1.0, "share": 0.0}},
    "S6_CAP_175": {"plan_name": "S6: Cap 175%", "curve": {"cap": 1.75}, "total_cap": 1.75},
}

# Personnel rules (all plans)
IC_RULES = {
    "proration": "days_in_seat",        # payout x days in seat / days in quarter
    "leaver_forfeits_exit_quarter": True,
    "new_hire_guarantee": False,
}
