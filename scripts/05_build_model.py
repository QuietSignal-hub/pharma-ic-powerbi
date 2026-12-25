"""
Phase 5: build the Power BI semantic model (PBIP / TMDL) and validate it against the data.

What it does
------------
1. Defines the star schema here, in one place: tables, columns (types, formats,
   visibility, sort order), Power Query (M) sources, hierarchies, relationships,
   calculated tables (what-if parameters, field parameter, bands) and RLS roles.
2. Parses powerbi/dax/measures.dax (the measure source of truth) into the
   '_Measures' table.
3. Validates before writing anything:
     - every source column exists in its data file, and data types are compatible;
     - relationship keys: one side unique, many side fully contained (no blank rows);
     - every DAX reference 'Table'[Column] resolves to a model column, every bare
       [Name] resolves to a measure (or an @-prefixed / [Value] helper column);
     - no circular measure references; brackets, parentheses and quotes balance;
     - "Trelegy" appears nowhere in the generated model.
4. Writes the PBIP project to powerbi/:
     AerovantIC.pbip
     AerovantIC.SemanticModel/  (definition.pbism + definition/ TMDL folder)
     AerovantIC.Report/         (blank report shell; pages are built in Desktop)
   Existing report pages are never overwritten (only created if missing).

Run from repo root:  .venv/bin/python scripts/05_build_model.py
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cfg  # noqa: E402

ROOT = cfg.ROOT if hasattr(cfg, "ROOT") else Path(__file__).resolve().parents[1]
PBI = ROOT / "powerbi"
DAX_FILE = PBI / "dax" / "measures.dax"
PROJECT = "AerovantIC"
SM = PBI / f"{PROJECT}.SemanticModel"
RPT = PBI / f"{PROJECT}.Report"
DEF = SM / "definition"
DATA = ROOT / "data"
DEFAULT_DATA_FOLDER = r"C:\pharma-ic-powerbi\data"

TAB = "\t"

# --------------------------------------------------------------------------- #
# Column / table specification helpers
# --------------------------------------------------------------------------- #
M_TYPES = {"int64": "Int64.Type", "double": "type number", "string": "type text",
           "dateTime": "type date", "boolean": "type logical", "decimal": "Currency.Type"}


def C(name, dtype, fmt=None, summ="none", hidden=False, sort=None, desc=None, key=False, cat=None):
    return dict(name=name, dtype=dtype, fmt=fmt, summ=summ, hidden=hidden, sort=sort, desc=desc, key=key, cat=cat)


def csv_src(rel: str, step: str = "Prepared") -> list[str]:
    return [
        f'Raw = Csv.Document(File.Contents(DataFolder & "\\{rel}"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        f"{step} = Table.PromoteHeaders(Raw, [PromoteAllScalars = true]),",
    ]


def parquet_src(rels: list[str], step: str = "Prepared") -> list[str]:
    files = ", ".join(f'"{r}"' for r in rels)
    return [
        f"Files = {{{files}}},",
        f'{step} = Table.Combine(List.Transform(Files, each Parquet.Document(File.Contents(DataFolder & "\\" & _)))),',
    ]


PLAN_NAMES = {pid: p["plan_name"] for pid, p in cfg.IC_PLANS.items()}
PLAN_RECORD = "[" + ", ".join(f'#"{k}" = "{v}"' for k, v in PLAN_NAMES.items()) + "]"

# Each import table: name, desc, files (for validation: list of (path, {source_col: model_col}) ),
# m (list of M lines producing step `Prepared`), columns, derived (model columns created in M)
TABLES: list[dict] = []

TABLES.append(dict(
    name="Fact_Rx",
    desc="REAL CMS Part D volume split into months (synthetic monthly allocation; annual totals reconcile exactly). Grain: month × prescriber × product, 2023–2024.",
    files=["synthetic/fact_rx_monthly_2023.parquet", "synthetic/fact_rx_monthly_2024.parquet"],
    m=parquet_src(["synthetic\\fact_rx_monthly_2023.parquet", "synthetic\\fact_rx_monthly_2024.parquet"]),
    columns=[
        C("month_start", "dateTime", "yyyy-mm", hidden=True),
        C("npi", "int64", "0", hidden=True),
        C("product_id", "int64", "0", hidden=True),
        C("trx", "int64", "#,##0", "sum", hidden=True, desc="Claims incl. refills (CMS Tot_Clms) allocated to the month."),
        C("fills_30day", "double", "#,##0.0", "sum", hidden=True),
        C("drug_cost", "double", "\\$#,##0", "sum", hidden=True),
    ]))

TABLES.append(dict(
    name="Fact_Rx_Annual",
    desc="REAL CMS Part D annual volume, 2022–2024. Grain: year × prescriber × product. Related to Dim_Date on 1 January of each year: use with Dim_Date[year] only.",
    files=["processed/fact_rx_annual.parquet"],
    m=parquet_src(["processed\\fact_rx_annual.parquet"], "Src") + [
        "Prepared = Table.AddColumn(Src, \"year_start\", each #date([year], 1, 1), type date),"],
    derived=["year_start"],
    columns=[
        C("year", "int64", "0", hidden=True),
        C("year_start", "dateTime", "yyyy", hidden=True),
        C("npi", "int64", "0", hidden=True),
        C("product_id", "int64", "0", hidden=True),
        C("trx", "int64", "#,##0", "sum", hidden=True),
        C("fills_30day", "double", "#,##0.0", "sum", hidden=True),
        C("drug_cost", "double", "\\$#,##0", "sum", hidden=True),
        C("benes", "int64", "#,##0", hidden=True, desc="Beneficiaries; blank when CMS suppresses counts under 11."),
        C("benes_suppressed", "boolean", hidden=True),
    ]))

TABLES.append(dict(
    name="Fact_Quota",
    desc="SYNTHETIC quarterly Respivra TRx quotas by territory (2024 plan year).",
    files=["synthetic/fact_quota.csv"],
    m=csv_src("synthetic\\fact_quota.csv"),
    columns=[
        C("territory_id", "string", hidden=True),
        C("quarter_start", "dateTime", "yyyy-mm-dd", hidden=True),
        C("year", "int64", "0", hidden=True),
        C("quarter", "int64", "0", hidden=True),
        C("quota_trx", "int64", "#,##0", "sum", hidden=True),
    ]))

TABLES.append(dict(
    name="Fact_Calls",
    desc="SYNTHETIC rep calls per prescriber per month, 2024.",
    files=["synthetic/fact_calls_2024.parquet"],
    m=parquet_src(["synthetic\\fact_calls_2024.parquet"]),
    columns=[
        C("month_start", "dateTime", "yyyy-mm", hidden=True),
        C("rep_id", "string", hidden=True),
        C("territory_id", "string", hidden=True),
        C("npi", "int64", "0", hidden=True),
        C("calls", "int64", "#,##0", "sum", hidden=True),
        C("target_tier", "string", hidden=True),
    ]))

TABLES.append(dict(
    name="Fact_Coverage",
    desc="SYNTHETIC share of each month a territory had a rep in seat (vacancies < 1).",
    files=["synthetic/territory_coverage_monthly.csv"],
    m=csv_src("synthetic\\territory_coverage_monthly.csv"),
    columns=[
        C("territory_id", "string", hidden=True),
        C("month_start", "dateTime", "yyyy-mm", hidden=True),
        C("covered_frac", "double", "0%", hidden=True),
    ]))

PAYOUT_COLS = [
    ("plan_id", "string", None), ("plan_name", "string", None), ("rep_id", "string", None),
    ("territory_id", "string", None), ("year", "int64", "0"), ("quarter", "int64", "0"),
    ("quarter_start", "dateTime", "yyyy-mm-dd"), ("days_in_quarter", "int64", "0"), ("days_in_seat", "int64", "0"),
    ("proration", "double", "0.0%"), ("left_before_quarter_end", "boolean", None), ("eligible", "boolean", None),
    ("quota_trx", "int64", "#,##0"), ("respivra_trx", "int64", "#,##0"), ("attainment", "double", "0.0%"),
    ("comp1_payout_pct", "double", "0.0%"), ("share_metric", "string", None), ("share_change_pts", "double", "+0.00;-0.00;0.00"),
    ("comp2_payout_pct", "double", "0.0%"), ("weighted_payout_pct", "double", "0.0%"), ("total_payout_pct", "double", "0.0%"),
    ("target_incentive_qtr", "double", "\\$#,##0.00"), ("target_prorated", "double", "\\$#,##0.00"),
    ("payout_earned", "double", "\\$#,##0.00"), ("payout_amount", "double", "\\$#,##0.00"),
    ("forfeited_amount", "double", "\\$#,##0.00"), ("fair_quota_trx", "double", "#,##0"),
    ("fair_attainment", "double", "0.0%"), ("fair_total_payout_pct", "double", "0.0%"),
    ("fair_payout_amount", "double", "\\$#,##0.00"), ("over_under_paid", "double", "+\\$#,##0.00;-\\$#,##0.00;\\$0.00"),
]
TABLES.append(dict(
    name="Fact_Payout",
    desc="SYNTHETIC audit copy of IC payouts from scripts/04_calc_payouts.py. Grain: plan × rep × quarter. Holds both plans: filter plan_id (payout measures do this via [Selected Plan ID]).",
    files=["synthetic/fact_payout.csv"],
    m=csv_src("synthetic\\fact_payout.csv"),
    columns=[C(n, t, f, hidden=n in {"rep_id", "territory_id", "quarter_start"}) for n, t, f in PAYOUT_COLS]))

TABLES.append(dict(
    name="Dim_Date",
    desc="Calendar 2022–2024 (marked as the date table). is_plan_year = 2024.",
    files=["synthetic/dim_date.csv"],
    m=csv_src("synthetic\\dim_date.csv"),
    date_table=True,
    columns=[
        C("date", "dateTime", "yyyy-mm-dd", key=True),
        C("year", "int64", "0"),
        C("quarter", "int64", "0"),
        C("month", "int64", "0", hidden=True),
        C("month_name", "string", sort="month"),
        C("month_short", "string", sort="month"),
        C("year_month", "string"),
        C("year_quarter", "string"),
        C("month_start", "dateTime", "mmm yyyy"),
        C("quarter_start", "dateTime", "yyyy-mm-dd"),
        C("day_of_week", "string", hidden=True),
        C("is_weekday", "boolean", hidden=True),
        C("is_plan_year", "boolean"),
    ],
    hierarchies={"Calendar": [("Year", "year"), ("Quarter", "year_quarter"), ("Month", "year_month")]}))

TABLES.append(dict(
    name="Dim_Prescriber",
    desc="REAL CMS prescribers (latest-year specialty and location) with SYNTHETIC territory alignment and call-plan tier.",
    files=["processed/dim_prescriber.parquet", "synthetic/prescriber_alignment.parquet"],
    m=[
        'P = Parquet.Document(File.Contents(DataFolder & "\\processed\\dim_prescriber.parquet")),',
        'A = Table.SelectColumns(Parquet.Document(File.Contents(DataFolder & "\\synthetic\\prescriber_alignment.parquet")), {"npi", "territory_id", "zip_imputed", "rank_in_territory", "target_tier", "planned_calls_per_month"}),',
        'Joined = Table.NestedJoin(P, {"npi"}, A, {"npi"}, "al", JoinKind.LeftOuter),',
        'Expanded = Table.ExpandTableColumn(Joined, "al", {"territory_id", "zip_imputed", "rank_in_territory", "target_tier", "planned_calls_per_month"}),',
        'Named = Table.AddColumn(Expanded, "prescriber_name", each Text.Combine({Text.Proper([last_name]), Text.Proper([first_name])}, ", "), type text),',
        'Prepared = Table.AddColumn(Named, "decile_band", each if [decile_2024] >= 8 then "High (D8–10)" else if [decile_2024] >= 4 then "Medium (D4–7)" else if [decile_2024] >= 1 then "Low (D1–3)" else "No 2024 Rx", type text),',
    ],
    derived=["prescriber_name", "decile_band"],
    columns=[
        C("npi", "int64", "0", key=True),
        C("prescriber_name", "string"),
        C("last_name", "string", hidden=True),
        C("first_name", "string", hidden=True),
        C("city", "string"),
        C("state", "string", cat="StateOrProvince"),
        C("zip5", "string", cat="PostalCode"),
        C("zip3", "string", hidden=True),
        C("ruca", "string", hidden=True),
        C("urbanicity", "string"),
        C("specialty", "string"),
        C("specialty_group", "string"),
        C("specialty_source", "string", hidden=True),
        C("first_year", "int64", "0", hidden=True),
        C("last_year", "int64", "0", hidden=True),
        C("n_years_active", "int64", "0", hidden=True),
        C("market_trx_2024", "int64", "#,##0", "sum"),
        C("respivra_trx_2024", "int64", "#,##0", "sum"),
        C("respivra_share_2024", "double", "0.0%"),
        C("decile_2024", "int64", "0"),
        C("decile_band", "string"),
        C("respivra_rank_2024", "int64", "#,##0", hidden=True),
        C("respivra_writer_pctile_2024", "int64", "0",
          desc="Top-N% bucket of 2024 Respivra writers (1 = top 1%); blank for non-writers. Pareto axis."),
        C("opportunity_trx_2024", "int64", "#,##0", "sum"),
        C("territory_id", "string", hidden=True),
        C("zip_imputed", "boolean", hidden=True),
        C("rank_in_territory", "int64", "0", hidden=True),
        C("target_tier", "string", desc="SYNTHETIC call-plan tier (A/B/C/Non-target)."),
        C("planned_calls_per_month", "double", "0.00", hidden=True),
    ]))

TABLES.append(dict(
    name="Dim_Product",
    desc="18 respiratory maintenance inhalers in the market basket. Respivra = product 1 (the renamed proxy brand).",
    files=["processed/dim_product.csv"],
    m=csv_src("processed\\dim_product.csv"),
    columns=[
        C("product_id", "int64", "0", key=True, hidden=True),
        C("product_name", "string", sort="sort_order"),
        C("product_type", "string"),
        C("generic_name", "string", hidden=True),
        C("molecule_family", "string"),
        C("therapeutic_class", "string"),
        C("competitive_segment", "string"),
        C("is_our_brand", "boolean"),
        C("sort_order", "int64", "0", hidden=True),
    ]))

TABLES.append(dict(
    name="Dim_Territory",
    desc="SYNTHETIC sales geography: 4 regions → 12 districts → 120 territories, with quota-setting basis and managers.",
    files=["synthetic/dim_territory.csv", "synthetic/territory_quota_basis.csv", "synthetic/dim_manager.csv"],
    m=csv_src("synthetic\\dim_territory.csv", "T") + [
        'BRaw = Csv.Document(File.Contents(DataFolder & "\\synthetic\\territory_quota_basis.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        'B = Table.SelectColumns(Table.PromoteHeaders(BRaw, [PromoteAllScalars = true]), {"territory_id", "quota_formula", "quota_annual", "quota_vs_formula"}),',
        'MRaw = Csv.Document(File.Contents(DataFolder & "\\synthetic\\dim_manager.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
        'M = Table.AddColumn(Table.PromoteHeaders(MRaw, [PromoteAllScalars = true]), "manager_name", each [first_name] & " " & [last_name], type text),',
        'DM = Table.RenameColumns(Table.SelectColumns(Table.SelectRows(M, each [role] = "District Manager"), {"manager_id", "manager_name"}), {{"manager_name", "district_manager"}}),',
        'RD = Table.RenameColumns(Table.SelectColumns(Table.SelectRows(M, each [role] = "Regional Director"), {"region_id", "manager_name"}), {{"manager_name", "regional_director"}}),',
        'J1 = Table.ExpandTableColumn(Table.NestedJoin(T, {"territory_id"}, B, {"territory_id"}, "b", JoinKind.LeftOuter), "b", {"quota_formula", "quota_annual", "quota_vs_formula"}),',
        'J2 = Table.ExpandTableColumn(Table.NestedJoin(J1, {"manager_id"}, DM, {"manager_id"}, "dm", JoinKind.LeftOuter), "dm", {"district_manager"}),',
        'J3 = Table.ExpandTableColumn(Table.NestedJoin(J2, {"region_id"}, RD, {"region_id"}, "rd", JoinKind.LeftOuter), "rd", {"regional_director"}),',
        'Prepared = Table.AddColumn(J3, "quota_setting", each let v = Number.From([quota_vs_formula], "en-US") in if v > 1.10 then "Above formula (>110%)" else if v < 0.90 then "Below formula (<90%)" else "In line (90–110%)", type text),',
    ],
    derived=["district_manager", "regional_director", "quota_setting"],
    columns=[
        C("territory_id", "string", key=True),
        C("territory_name", "string"),
        C("district_id", "string", hidden=True),
        C("district_name", "string"),
        C("region_id", "string", hidden=True),
        C("region_name", "string"),
        C("manager_id", "string", hidden=True),
        C("district_manager", "string"),
        C("regional_director", "string"),
        C("current_rep_id", "string", hidden=True),
        C("primary_state", "string", cat="StateOrProvince"),
        C("states", "string"),
        C("n_zip5", "int64", "#,##0", hidden=True),
        C("n_prescribers", "int64", "#,##0", "sum"),
        C("pct_prescribers_metro", "double", "0%"),
        C("market_trx_2023", "int64", "#,##0", "sum"),
        C("respivra_trx_2023", "int64", "#,##0", "sum"),
        C("respivra_share_2023", "double", "0.0%"),
        C("quota_formula", "double", "#,##0", "sum", desc="Annual formula quota (70% history × 1.22 growth / 30% potential)."),
        C("quota_annual", "int64", "#,##0", "sum", desc="Annual quota actually set."),
        C("quota_vs_formula", "double", "0.00x"),
        C("quota_setting", "string"),
    ],
    hierarchies={"Geography": [("Region", "region_name"), ("District", "district_name"), ("Territory", "territory_name")]}))

TABLES.append(dict(
    name="Dim_Rep",
    desc="SYNTHETIC rep roster (fake names). One row per rep incl. leavers and replacements. Not related to Dim_Territory (avoids an ambiguous path from Fact_Calls); RLS filters it directly.",
    files=["synthetic/dim_rep.csv"],
    m=csv_src("synthetic\\dim_rep.csv"),
    columns=[
        C("rep_id", "string", key=True),
        C("rep_name", "string"),
        C("first_name", "string", hidden=True),
        C("last_name", "string", hidden=True),
        C("email", "string", hidden=True),
        C("territory_id", "string", hidden=True),
        C("district_id", "string", hidden=True),
        C("region_id", "string", hidden=True),
        C("manager_id", "string", hidden=True),
        C("hire_date", "dateTime", "yyyy-mm-dd"),
        C("termination_date", "dateTime", "yyyy-mm-dd"),
        C("status_at_plan_year_end", "string"),
        C("tenure_years", "double", "0.0"),
        C("is_new_hire_plan_year", "boolean"),
        C("base_salary", "double", "\\$#,##0"),
        C("target_incentive_annual", "int64", "\\$#,##0"),
        C("effort_index", "double", "0.00", hidden=True),
    ]))

TABLES.append(dict(
    name="Dim_Plan",
    desc="The two IC plans (slicer / bookmark target). Disconnected: payout measures read it through [Selected Plan ID].",
    files=["synthetic/scenario_results.csv"],
    m=csv_src("synthetic\\scenario_results.csv", "S") + [
        'Plans = Table.SelectColumns(Table.SelectRows(S, each [type] = "Plan"), {"plan_id", "plan_name"}),',
        'Prepared = Table.AddIndexColumn(Plans, "plan_order", 1, 1, Int64.Type),',
    ],
    derived=["plan_order"],
    columns=[
        C("plan_id", "string", hidden=True),
        C("plan_name", "string", sort="plan_order"),
        C("plan_order", "int64", "0", hidden=True),
    ]))

TABLES.append(dict(
    name="Dim_PayCurve",
    desc="Component 1 curve tiers for each plan (documentation table).",
    files=["synthetic/dim_pay_curve.csv"],
    m=csv_src("synthetic\\dim_pay_curve.csv"),
    columns=[
        C("plan_id", "string"), C("tier_order", "int64", "0"), C("tier_name", "string", sort="tier_order"),
        C("attainment_from", "double", "0%"), C("attainment_to", "double", "0%"),
        C("payout_at_from", "double", "0%"), C("slope", "double", "0.00x"), C("cap", "double", "0%"),
    ]))

TABLES.append(dict(
    name="Dim_ShareGrid",
    desc="Component 2 share-change grids (±999 = open-ended band). Used by the simulator's grid lookup.",
    files=["synthetic/dim_share_grid.csv"],
    m=csv_src("synthetic\\dim_share_grid.csv", "G") + [
        'Prepared = Table.AddColumn(G, "band_label", each let f = Number.From([share_change_from_pts], "en-US"), t = Number.From([share_change_to_pts], "en-US") in if f <= -999 then "< " & Number.ToText(t, "0.00") & " pts" else if t >= 999 then "≥ " & Number.ToText(f, "0.00") & " pts" else Number.ToText(f, "0.00") & " to " & Number.ToText(t, "0.00") & " pts", type text),',
    ],
    derived=["band_label"],
    columns=[
        C("plan_id", "string"), C("band_order", "int64", "0"), C("share_metric", "string", hidden=True),
        C("share_change_from_pts", "double", "0.00"), C("share_change_to_pts", "double", "0.00"),
        C("payout_pct", "double", "0%"), C("band_label", "string", sort="band_order"),
    ]))

TABLES.append(dict(
    name="Pay Curve Points",
    desc="Component 1 payout % at every 0.5% of attainment (0–200%) for both plans: x-axis for curve charts.",
    files=["synthetic/pay_curve_points.csv"],
    m=csv_src("synthetic\\pay_curve_points.csv", "P") + [
        f"PlanNames = {PLAN_RECORD},",
        'Prepared = Table.AddColumn(P, "plan_name", each Record.FieldOrDefault(PlanNames, [plan_id], [plan_id]), type text),',
    ],
    derived=["plan_name"],
    columns=[
        C("plan_id", "string", hidden=True), C("plan_name", "string"),
        C("attainment", "double", "0%"), C("payout_pct", "double", "0%"),
    ]))

TABLES.append(dict(
    name="Scenario_Results",
    desc="Python results for both plans and six single-lever scenarios (national, 2024 data).",
    files=["synthetic/scenario_results.csv"],
    m=csv_src("synthetic\\scenario_results.csv"),
    columns=[
        C("plan_id", "string", hidden=True), C("type", "string"), C("plan_name", "string"),
        C("ic_spend", "double", "\\$#,##0"), C("ic_budget", "int64", "\\$#,##0"),
        C("spend_vs_budget", "double", "0.0%"), C("spend_vs_target_pool", "double", "0.0%"),
        C("ic_cost_per_respivra_trx", "double", "\\$0.00"), C("rep_quarters_eligible", "int64", "0"),
        C("pct_rep_quarters_paid", "double", "0.0%"), C("pct_rep_quarters_below_threshold", "double", "0.0%"),
        C("pct_rep_quarters_at_cap", "double", "0.0%"), C("payout_pct_p10", "double", "0%"),
        C("payout_pct_median", "double", "0%"), C("payout_pct_p90", "double", "0%"),
        C("corr_attainment_payout", "double", "0.00"), C("comp2_avg_q1_to_q4", "string"),
        C("top_vs_bottom_quartile_pay_ratio", "double", "0.00x"),
        C("overpaid_from_quota_setting", "double", "\\$#,##0"), C("underpaid_from_quota_setting", "double", "\\$#,##0"),
        C("forfeited", "double", "\\$#,##0"),
    ]))

TABLES.append(dict(
    name="Sec_UserAccess",
    desc="RLS mapping: user email → role scope. Fictional users from the synthetic roster, plus any real logins listed in data/local/sec_user_access_local.csv (gitignored; same columns).",
    files=["synthetic/sec_user_access.csv"],
    hidden=True,
    m=csv_src("synthetic\\sec_user_access.csv", "Base") + [
        'LocalBin = try Binary.Buffer(File.Contents(DataFolder & "\\local\\sec_user_access_local.csv")) otherwise null,',
        'Local = if LocalBin = null then Table.FirstN(Base, 0) else Table.PromoteHeaders(Csv.Document(LocalBin, [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]), [PromoteAllScalars = true]),',
        'Prepared = Table.TransformColumns(Table.Combine({Base, Local}), {{"user_email", Text.Lower, type text}}),',
    ],
    columns=[C("user_email", "string"), C("user_name", "string"), C("role", "string"),
             C("region_id", "string"), C("district_id", "string")]))

# --------------------------------------------------------------------------- #
# Calculated tables (DAX)
# --------------------------------------------------------------------------- #
def whatif(name, col, lo, hi, step, div, fmt, desc):
    return dict(name=name, desc=desc, calc=True, whatif=True,
                dax=f'SELECTCOLUMNS ( GENERATESERIES ( {lo}, {hi}, {step} ), "{col}", [Value] / {div} )',
                columns=[C(col, "double", fmt)])


CALC_TABLES = [
    whatif("Sim Threshold", "Threshold", 50, 95, 5, 100, "0%", "What-if slider: attainment threshold (50–95%). Integers ÷ 100 so values are exact."),
    whatif("Sim Accelerator", "Accelerator Slope", 100, 400, 25, 100, "0.00x", "What-if slider: accelerator slope above 100% (1.00×–4.00×)."),
    whatif("Sim Accelerator End", "Accelerator End", 105, 150, 5, 100, "0%", "What-if slider: attainment where the accelerator ends (105–150%)."),
    whatif("Sim Cap", "Cap", 120, 300, 10, 100, "0%", "What-if slider: payout cap (120–300% of target)."),
    whatif("Sim Attainment Weight", "Attainment Weight", 50, 100, 5, 100, "0%", "What-if slider: component 1 weight (50–100%); share gets the rest."),
    dict(name="Sim Share Grid", desc="Simulator choice of share-change grid.", calc=True,
         dax='DATATABLE ( "plan_id", STRING, "Share Grid", STRING, "grid_order", INTEGER, { '
             '{ "2024_CURRENT", "2024 grid (100% at +1.0 to +1.5 pts)", 1 }, '
             '{ "2025_PROPOSED", "Mature-brand grid (100% at +0.25 to +0.75 pts)", 2 } } )',
         columns=[C("plan_id", "string", hidden=True), C("Share Grid", "string", sort="grid_order"),
                  C("grid_order", "int64", "0", hidden=True)]),
    dict(name="Payout Band", desc="Histogram bands of payout % of target (25-point steps).", calc=True,
         dax='SELECTCOLUMNS ( GENERATESERIES ( 0, 175, 25 ), '
             '"band_order", INT ( [Value] / 25 ) + 1, '
             '"band_label", IF ( [Value] = 175, "175%+", FORMAT ( [Value], "0" ) & "–" & FORMAT ( [Value] + 25, "0" ) & "%" ), '
             '"band_from", [Value] / 100, '
             '"band_to", IF ( [Value] = 175, 9.99, ( [Value] + 25 ) / 100 ) )',
         columns=[C("band_order", "int64", "0", hidden=True), C("band_label", "string", sort="band_order"),
                  C("band_from", "double", "0%", hidden=True), C("band_to", "double", "0%", hidden=True)]),
]

FIELD_PARAM = dict(
    name="Metric Selector",
    desc="Field parameter: lets the viewer switch the measure shown on the trend and ranking charts.",
    items=[("Respivra TRx", "Respivra TRx"), ("Respivra Share %", "Respivra Share %"),
           ("Market TRx", "Market TRx"), ("Respivra TRx YoY %", "Respivra TRx YoY %"),
           ("Share Change vs PY (pts)", "Share Change vs PY (pts)"), ("Calls", "Calls")])

# --------------------------------------------------------------------------- #
# Relationships (many → one, single direction)
# --------------------------------------------------------------------------- #
RELATIONSHIPS = [
    ("Fact_Rx", "month_start", "Dim_Date", "date"),
    ("Fact_Rx", "npi", "Dim_Prescriber", "npi"),
    ("Fact_Rx", "product_id", "Dim_Product", "product_id"),
    ("Fact_Rx_Annual", "year_start", "Dim_Date", "date"),
    ("Fact_Rx_Annual", "npi", "Dim_Prescriber", "npi"),
    ("Fact_Rx_Annual", "product_id", "Dim_Product", "product_id"),
    ("Dim_Prescriber", "territory_id", "Dim_Territory", "territory_id"),
    ("Fact_Quota", "territory_id", "Dim_Territory", "territory_id"),
    ("Fact_Quota", "quarter_start", "Dim_Date", "date"),
    ("Fact_Calls", "npi", "Dim_Prescriber", "npi"),
    ("Fact_Calls", "rep_id", "Dim_Rep", "rep_id"),
    ("Fact_Calls", "month_start", "Dim_Date", "date"),
    ("Fact_Coverage", "territory_id", "Dim_Territory", "territory_id"),
    ("Fact_Coverage", "month_start", "Dim_Date", "date"),
    ("Fact_Payout", "territory_id", "Dim_Territory", "territory_id"),
    ("Fact_Payout", "rep_id", "Dim_Rep", "rep_id"),
    ("Fact_Payout", "quarter_start", "Dim_Date", "date"),
]

# --------------------------------------------------------------------------- #
# Row-level security (dynamic, USERPRINCIPALNAME against Sec_UserAccess)
# --------------------------------------------------------------------------- #
def scope(col):
    return (f"CALCULATETABLE ( VALUES ( Sec_UserAccess[{col}] ), "
            f"Sec_UserAccess[user_email] = LOWER ( USERPRINCIPALNAME () ) )")


SELF = "Sec_UserAccess[user_email] = LOWER ( USERPRINCIPALNAME () )"
ROLES = {
    "National": {},
    "Regional Director": {
        "Dim_Territory": f"Dim_Territory[region_id] IN {scope('region_id')}",
        "Dim_Rep": f"Dim_Rep[region_id] IN {scope('region_id')}",
        "Sec_UserAccess": SELF,
    },
    "District Manager": {
        "Dim_Territory": f"Dim_Territory[district_id] IN {scope('district_id')}",
        "Dim_Rep": f"Dim_Rep[district_id] IN {scope('district_id')}",
        "Sec_UserAccess": SELF,
    },
}


# =========================================================================== #
# DAX parsing
# =========================================================================== #
PROP_RE = re.compile(r'^\s*,\s*(FormatString|DisplayFolder|Description)\s*=\s*"(.*)"\s*$')


def parse_measures(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    blocks = re.split(r"(?m)^(?=MEASURE\s)", text)
    out = []
    for b in blocks[1:]:
        lines = b.rstrip().split("\n")
        m = re.match(r"MEASURE\s+'_Measures'\[(.+?)\]\s*=\s*(.*)$", lines[0])
        if not m:
            raise ValueError(f"Bad MEASURE header: {lines[0]}")
        name, first = m.group(1), m.group(2).strip()
        expr, props = ([first] if first else []), {}
        for ln in lines[1:]:
            pm = PROP_RE.match(ln)
            if pm:
                props[pm.group(1)] = pm.group(2)
            elif props:
                if ln.strip() and not ln.strip().startswith("//"):
                    raise ValueError(f"{name}: text after properties: {ln!r}")
            else:
                expr.append(ln)
        while expr and not expr[-1].strip():
            expr.pop()
        # dedent the 4-space body indent
        body = [e[4:] if e.startswith("    ") else e for e in expr]
        out.append(dict(name=name, expr=body, **{k.lower(): v for k, v in props.items()}))
    return out


def strip_dax(expr: str) -> str:
    """Remove string literals and comments so reference scanning is safe."""
    expr = re.sub(r'"(?:[^"]|"")*"', '""', expr)
    expr = re.sub(r"//[^\n]*", "", expr)
    expr = re.sub(r"/\*.*?\*/", "", expr, flags=re.S)
    return expr


QREF = re.compile(r"('(?:[^']|'')+'|[A-Za-z_][A-Za-z0-9_]*)\s*\[([^\]]+)\]")
BREF = re.compile(r"\[([^\]]+)\]")


def refs(expr: str) -> tuple[list[tuple[str, str]], list[str]]:
    s = strip_dax(expr)
    q = [(t.strip("'").replace("''", "'"), c) for t, c in QREF.findall(s)]
    s2 = QREF.sub("", s)
    return q, BREF.findall(s2)


def balanced(expr: str) -> bool:
    s = strip_dax(expr)
    s = re.sub(r"'(?:[^']|'')+'", "''", s)
    depth = {"(": 0, "[": 0, "{": 0}
    pairs = {")": "(", "]": "[", "}": "{"}
    for ch in s:
        if ch in depth:
            depth[ch] += 1
        elif ch in pairs:
            depth[pairs[ch]] -= 1
            if depth[pairs[ch]] < 0:
                return False
    return all(v == 0 for v in depth.values()) and expr.count('"') % 2 == 0


# =========================================================================== #
# Validation
# =========================================================================== #
def file_columns(rel: str) -> dict[str, str]:
    p = DATA / rel
    if p.suffix == ".parquet":
        sch = pq.read_schema(p)
        return {f.name: str(f.type) for f in sch}
    return {c: str(t) for c, t in pd.read_csv(p, nrows=500).dtypes.items()}


def compatible(model_type: str, src_type: str) -> bool:
    s = src_type.lower()
    if model_type == "string":
        return True
    if model_type == "int64":
        return any(k in s for k in ("int", "str", "object", "string"))  # npi strings convert to int
    if model_type == "double":
        return any(k in s for k in ("float", "double", "int"))
    if model_type == "boolean":
        return "bool" in s
    if model_type == "dateTime":
        return any(k in s for k in ("date", "timestamp", "str", "object"))
    return True


def load_frame(t: dict, cols: list[str]) -> pd.DataFrame:
    """Load the model table's data in pandas (mirrors the M logic needed for key checks)."""
    name = t["name"]
    if name == "Fact_Rx_Annual":
        d = pd.read_parquet(DATA / t["files"][0], columns=[c for c in cols if c != "year_start"] + ["year"])
        d["year_start"] = pd.to_datetime(d["year"].astype(str) + "-01-01")
        return d[cols]
    if name == "Dim_Prescriber":
        d = pd.read_parquet(DATA / "processed/dim_prescriber.parquet", columns=["npi"])
        a = pd.read_parquet(DATA / "synthetic/prescriber_alignment.parquet", columns=["npi", "territory_id"])
        return d.merge(a, on="npi", how="left")[[c for c in cols]]
    frames = []
    for rel in t["files"][: (2 if name == "Fact_Rx" else 1)]:
        p = DATA / rel
        frames.append(pd.read_parquet(p, columns=cols) if p.suffix == ".parquet" else pd.read_csv(p, usecols=cols))
    return pd.concat(frames, ignore_index=True)


def norm(s: pd.Series, dtype: str) -> pd.Series:
    if dtype == "dateTime":
        return pd.to_datetime(s).dt.normalize()
    if dtype == "int64":
        return pd.to_numeric(s).astype("int64")
    return s.astype(str)


def validate(measures: list[dict]) -> list[tuple[str, bool, str]]:
    checks = []
    model_cols: dict[str, dict[str, str]] = {}

    # 1. source columns exist and types are compatible
    bad = []
    for t in TABLES:
        avail = {}
        for rel in t["files"]:
            avail.update(file_columns(rel))
        derived = set(t.get("derived", []))
        if t["name"] == "Dim_Territory":
            avail.update({"quota_formula": "float", "quota_annual": "int", "quota_vs_formula": "float"})
        if t["name"] == "Dim_Plan":
            avail = {"plan_id": "str", "plan_name": "str"}
        for c in t["columns"]:
            if c["name"] in derived:
                continue
            if c["name"] not in avail:
                bad.append(f"{t['name']}.{c['name']} missing")
            elif not compatible(c["dtype"], avail[c["name"]]):
                bad.append(f"{t['name']}.{c['name']} {c['dtype']} vs {avail[c['name']]}")
        model_cols[t["name"]] = {c["name"]: c["dtype"] for c in t["columns"]}
    checks.append(("source_columns_exist_and_types_compatible", not bad, "; ".join(bad[:8]) or "all columns found"))

    for t in CALC_TABLES:
        model_cols[t["name"]] = {c["name"]: c["dtype"] for c in t["columns"]}
    model_cols[FIELD_PARAM["name"]] = {FIELD_PARAM["name"]: "string", f"{FIELD_PARAM['name']} Fields": "string",
                                       f"{FIELD_PARAM['name']} Order": "int64"}
    model_cols["_Measures"] = {"_": "int64"}

    # 2. relationships: keys exist, one side unique, many side contained, no ambiguity in table pairs
    rel_msgs = []
    cache: dict[tuple[str, str], pd.Series] = {}
    tbl = {t["name"]: t for t in TABLES}

    def series(tn, cn):
        if (tn, cn) not in cache:
            t = tbl[tn]
            dtype = model_cols[tn][cn]
            if tn == "Dim_Date" and cn == "date":
                s = pd.read_csv(DATA / "synthetic/dim_date.csv", usecols=["date"])["date"]
            else:
                s = load_frame(t, [cn])[cn]
            cache[(tn, cn)] = norm(s.dropna(), dtype) if s.notna().all() else norm(s, dtype) if dtype == "string" else norm(s.dropna(), dtype)
            cache[(tn, cn, "nulls")] = int(s.isna().sum())
        return cache[(tn, cn)]

    for ft, fc, tt, tc in RELATIONSHIPS:
        if fc not in model_cols[ft] or tc not in model_cols[tt]:
            rel_msgs.append(f"{ft}.{fc}->{tt}.{tc}: column missing")
            continue
        if model_cols[ft][fc] != model_cols[tt][tc]:
            rel_msgs.append(f"{ft}.{fc}->{tt}.{tc}: type mismatch")
        one = series(tt, tc)
        many = series(ft, fc)
        if one.duplicated().any():
            rel_msgs.append(f"{tt}.{tc} not unique")
        missing = set(many.unique()) - set(one.unique())
        if missing:
            rel_msgs.append(f"{ft}.{fc}: {len(missing)} keys not in {tt} (e.g. {sorted(map(str, missing))[:3]})")
        if cache[(ft, fc, "nulls")]:
            rel_msgs.append(f"{ft}.{fc}: {cache[(ft, fc, 'nulls')]} blank keys")
    checks.append(("relationship_keys_unique_and_contained", not rel_msgs, "; ".join(rel_msgs) or f"{len(RELATIONSHIPS)} relationships OK"))

    # ambiguity: more than one path between any two tables
    adj = defaultdict(list)
    for ft, _, tt, _ in RELATIONSHIPS:
        adj[ft].append(tt)

    def paths(a, b, seen=()):
        if a == b:
            return 1
        return sum(paths(n, b, seen + (a,)) for n in adj[a] if n not in seen)
    names = list(model_cols)
    amb = [f"{a}->{b}" for a in names for b in names if a != b and paths(a, b) > 1]
    checks.append(("no_ambiguous_filter_paths", not amb, ", ".join(amb) or "single path between every table pair"))

    # 3. DAX references
    mnames = {m["name"] for m in measures}
    dups = [n for n in mnames if sum(m["name"] == n for m in measures) > 1]
    checks.append(("measure_names_unique", not dups, ", ".join(dups) or f"{len(measures)} measures"))
    col_clash = [n for n in mnames if any(n in cols for cols in model_cols.values())]
    checks.append(("measure_names_do_not_clash_with_columns", not col_clash, ", ".join(col_clash) or "OK"))

    unresolved, unbalanced, deps = [], [], {}
    dax_sources = [(m["name"], "\n".join(m["expr"])) for m in measures]
    dax_sources += [(f"table {t['name']}", t["dax"]) for t in CALC_TABLES]
    dax_sources += [(f"role {r}/{t}", e) for r, perms in ROLES.items() for t, e in perms.items()]
    for name, expr in dax_sources:
        if not balanced(expr):
            unbalanced.append(name)
        q, b = refs(expr)
        for t, c in q:
            if t == "_Measures":
                if c not in mnames:
                    unresolved.append(f"{name}: '_Measures'[{c}]")
            elif t not in model_cols:
                unresolved.append(f"{name}: table {t}")
            elif c not in model_cols[t]:
                unresolved.append(f"{name}: {t}[{c}]")
        for r in b:
            if r in mnames or r.startswith("@") or r == "Value":
                continue
            unresolved.append(f"{name}: [{r}]")
        deps[name] = {r for r in b if r in mnames}
    checks.append(("dax_references_resolve", not unresolved, "; ".join(unresolved[:10]) or "all references resolve"))
    checks.append(("dax_brackets_balanced", not unbalanced, ", ".join(unbalanced) or "OK"))

    # cycles
    state, cyc = {}, []

    def visit(n, stack):
        state[n] = 1
        for d in deps.get(n, ()):
            if state.get(d) == 1:
                cyc.append(" -> ".join(stack + [d]))
            elif not state.get(d):
                visit(d, stack + [d])
        state[n] = 2
    for n in mnames:
        if not state.get(n):
            visit(n, [n])
    checks.append(("no_circular_measure_references", not cyc, "; ".join(cyc[:3]) or "OK"))

    missing_meta = [m["name"] for m in measures if not m.get("description") or not m.get("displayfolder")]
    checks.append(("every_measure_has_description_and_folder", not missing_meta, ", ".join(missing_meta) or "OK"))

    fp_missing = [m for _, m in FIELD_PARAM["items"] if m not in mnames]
    checks.append(("field_parameter_measures_exist", not fp_missing, ", ".join(fp_missing) or "OK"))

    # data sanity used by the RLS design
    sec = pd.read_csv(DATA / "synthetic/sec_user_access.csv")
    ter = pd.read_csv(DATA / "synthetic/dim_territory.csv")
    rd_ok = set(sec.loc[sec.role == "Regional Director", "region_id"]) == set(ter.region_id)
    dm_ok = set(sec.loc[sec.role == "District Manager", "district_id"]) == set(ter.district_id)
    checks.append(("rls_every_region_and_district_has_a_user", rd_ok and dm_ok, f"{len(sec)} users"))
    return checks


# =========================================================================== #
# TMDL writers
# =========================================================================== #
def q(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else "'" + name.replace("'", "''") + "'"


def desc_lines(text: str | None, indent: int) -> list[str]:
    return [TAB * indent + "/// " + text] if text else []


def column_tmdl(c: dict, calc: bool = False) -> list[str]:
    out = desc_lines(c["desc"], 1) + [f"{TAB}column {q(c['name'])}", f"{TAB*2}dataType: {c['dtype']}"]
    if c["hidden"]:
        out.append(f"{TAB*2}isHidden")
    if c["key"]:
        out.append(f"{TAB*2}isKey")
    if c["fmt"]:
        out.append(f"{TAB*2}formatString: {c['fmt']}")
    out.append(f"{TAB*2}summarizeBy: {c['summ']}")
    if c["cat"]:
        out.append(f"{TAB*2}dataCategory: {c['cat']}")
    if calc:
        out += [f"{TAB*2}isNameInferred", f"{TAB*2}sourceColumn: [{c['name']}]"]
    else:
        out.append(f"{TAB*2}sourceColumn: {c['name']}")
    if c["sort"]:
        out.append(f"{TAB*2}sortByColumn: {q(c['sort'])}")
    out.append("")
    return out


def m_expression(t: dict) -> list[str]:
    cols = [c["name"] for c in t["columns"]]
    sel = ", ".join(f'"{c}"' for c in cols)
    types = ", ".join(f'{{"{c["name"]}", {M_TYPES[c["dtype"]]}}}' for c in t["columns"])
    lines = ["let"] + [f"    {ln}" for ln in t["m"]] + [
        f"    Selected = Table.SelectColumns(Prepared, {{{sel}}}),",
        f'    Typed = Table.TransformColumnTypes(Selected, {{{types}}}, "en-US")',
        "in",
        "    Typed",
    ]
    return lines


def table_tmdl(t: dict) -> str:
    out = desc_lines(t["desc"], 0) + [f"table {q(t['name'])}"]
    if t.get("hidden"):
        out.append(f"{TAB}isHidden")
    if t.get("date_table"):
        out.append(f"{TAB}dataCategory: Time")
    out.append("")
    for c in t["columns"]:
        out += column_tmdl(c)
    for h, levels in t.get("hierarchies", {}).items():
        out.append(f"{TAB}hierarchy {q(h)}")
        out.append("")
        for lvl, col in levels:
            out += [f"{TAB*2}level {q(lvl)}", f"{TAB*3}column: {q(col)}", ""]
    out += [f"{TAB}partition {q(t['name'])} = m", f"{TAB*2}mode: import", f"{TAB*2}source ="]
    out += [TAB * 4 + ln for ln in m_expression(t)]
    out.append("")
    return "\n".join(out) + "\n"


def calc_table_tmdl(t: dict) -> str:
    out = desc_lines(t["desc"], 0) + [f"table {q(t['name'])}", ""]
    for c in t["columns"]:
        out += column_tmdl(c, calc=True)
        if t.get("whatif"):  # marks the column as a numeric-range (what-if) parameter, as Desktop does
            out += [f"{TAB*2}extendedProperty ParameterMetadata =", f"{TAB*4}{{", f'{TAB*4}  "version": 0', f"{TAB*4}}}", ""]
    out += [f"{TAB}partition {q(t['name'])} = calculated", f"{TAB*2}mode: import",
            f"{TAB*2}source = {t['dax']}", ""]
    return "\n".join(out) + "\n"


def field_param_tmdl(fp: dict) -> str:
    n = fp["name"]
    rows = ",\n".join(
        f'{TAB*4}("{label}", NAMEOF(\'_Measures\'[{meas}]), {i})' for i, (label, meas) in enumerate(fp["items"]))
    out = desc_lines(fp["desc"], 0) + [
        f"table {q(n)}", "",
        f"{TAB}column {q(n)}", f"{TAB*2}dataType: string", f"{TAB*2}summarizeBy: none",
        f"{TAB*2}sourceColumn: [Value1]", f"{TAB*2}sortByColumn: {q(n + ' Order')}", "",
        f"{TAB*2}relatedColumnDetails", f"{TAB*3}groupByColumn: {q(n + ' Fields')}", "",
        f"{TAB}column {q(n + ' Fields')}", f"{TAB*2}dataType: string", f"{TAB*2}isHidden",
        f"{TAB*2}summarizeBy: none", f"{TAB*2}sourceColumn: [Value2]", "",
        f"{TAB*2}extendedProperty ParameterMetadata =", f"{TAB*4}{{", f'{TAB*4}  "version": 3,',
        f'{TAB*4}  "kind": 2', f"{TAB*4}}}", "",
        f"{TAB}column {q(n + ' Order')}", f"{TAB*2}dataType: int64", f"{TAB*2}isHidden",
        f"{TAB*2}formatString: 0", f"{TAB*2}summarizeBy: none", f"{TAB*2}sourceColumn: [Value3]", "",
        f"{TAB}partition {q(n)} = calculated", f"{TAB*2}mode: import", f"{TAB*2}source =",
        f"{TAB*4}{{", rows, f"{TAB*4}}}", "",
    ]
    return "\n".join(out) + "\n"


def measures_tmdl(measures: list[dict]) -> str:
    out = ["/// Measure table generated from powerbi/dax/measures.dax by scripts/05_build_model.py. Do not edit here.",
           "table _Measures", ""]
    for m in measures:
        out += desc_lines(m.get("description"), 1)
        if len(m["expr"]) == 1:
            out.append(f"{TAB}measure {q(m['name'])} = {m['expr'][0].strip()}")
        else:
            out.append(f"{TAB}measure {q(m['name'])} =")
            out += [(TAB * 3 + ln) if ln.strip() else "" for ln in m["expr"]]
        if m.get("formatstring"):
            out.append(f"{TAB*2}formatString: {m['formatstring']}")
        if m.get("displayfolder"):
            out.append(f"{TAB*2}displayFolder: {m['displayfolder']}")
        out.append("")
    out += [f"{TAB}column _", f"{TAB*2}dataType: int64", f"{TAB*2}isHidden", f"{TAB*2}summarizeBy: none",
            f"{TAB*2}isNameInferred", f"{TAB*2}sourceColumn: [_]", "",
            f"{TAB}partition _Measures = calculated", f"{TAB*2}mode: import", f'{TAB*2}source = ROW ( "_", 0 )', ""]
    return "\n".join(out) + "\n"


def relationships_tmdl() -> str:
    out = []
    for ft, fc, tt, tc in RELATIONSHIPS:
        rid = f"rel_{re.sub(r'[^A-Za-z0-9]', '', ft)}_{fc}_{re.sub(r'[^A-Za-z0-9]', '', tt)}"
        out += [f"relationship {rid}", f"{TAB}fromColumn: {q(ft)}.{q(fc)}", f"{TAB}toColumn: {q(tt)}.{q(tc)}", ""]
    return "\n".join(out) + "\n"


def role_tmdl(name: str, perms: dict) -> str:
    out = [f"role {q(name)}", f"{TAB}modelPermission: read", ""]
    for t, e in perms.items():
        out += [f"{TAB}tablePermission {q(t)} = {e}", ""]
    return "\n".join(out) + "\n"


def write_model(measures: list[dict]) -> list[Path]:
    if DEF.exists():
        shutil.rmtree(DEF)
    (DEF / "tables").mkdir(parents=True)
    (DEF / "roles").mkdir()
    written = []

    def w(path: Path, text: str):
        path.write_text(text, encoding="utf-8", newline="\n")
        written.append(path)

    w(DEF / "database.tmdl", f"database\n{TAB}compatibilityLevel: 1567\n")
    order = json.dumps(["DataFolder"] + [t["name"] for t in TABLES])
    w(DEF / "model.tmdl", "\n".join([
        "model Model",
        f"{TAB}culture: en-US",
        f"{TAB}defaultPowerBIDataSourceVersion: powerBI_V3",
        f"{TAB}discourageImplicitMeasures",
        f"{TAB}sourceQueryCulture: en-US",
        f"{TAB}dataAccessOptions",
        f"{TAB*2}legacyRedirects",
        f"{TAB*2}returnErrorValuesAsNull",
        "",
        f"annotation PBI_QueryOrder = {order}",
        "",
        "annotation __PBI_TimeIntelligenceEnabled = 0",
        "",
    ]) + "\n")
    w(DEF / "expressions.tmdl", "\n".join([
        "/// Folder holding processed/, synthetic/ and local/. Set to your clone's data folder (powerbi/setup/Set-DataFolder.ps1 does it).",
        f'expression DataFolder = "{DEFAULT_DATA_FOLDER}" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]',
        f"{TAB}annotation PBI_ResultType = Text",
        "",
    ]) + "\n")
    for t in TABLES:
        w(DEF / "tables" / f"{t['name']}.tmdl", table_tmdl(t))
    for t in CALC_TABLES:
        w(DEF / "tables" / f"{t['name']}.tmdl", calc_table_tmdl(t))
    w(DEF / "tables" / f"{FIELD_PARAM['name']}.tmdl", field_param_tmdl(FIELD_PARAM))
    w(DEF / "tables" / "_Measures.tmdl", measures_tmdl(measures))
    w(DEF / "relationships.tmdl", relationships_tmdl())
    for r, perms in ROLES.items():
        w(DEF / "roles" / f"{r}.tmdl", role_tmdl(r, perms))

    # project shell files
    SM.mkdir(exist_ok=True)
    w(SM / "definition.pbism", json.dumps({"version": "4.0", "settings": {}}, indent=2) + "\n")
    w(PBI / f"{PROJECT}.pbip", json.dumps({
        "version": "1.0", "artifacts": [{"report": {"path": f"{PROJECT}.Report"}}],
        "settings": {"enableAutoRecovery": True}}, indent=2) + "\n")
    RPT.mkdir(exist_ok=True)
    w(RPT / "definition.pbir", json.dumps({
        "version": "4.0", "datasetReference": {"byPath": {"path": f"../{PROJECT}.SemanticModel"}}}, indent=2) + "\n")
    report_json = RPT / "report.json"
    if not report_json.exists() and not (RPT / "definition").exists():
        section = {"config": "{}", "displayName": "Executive Summary", "displayOption": 1, "filters": "[]",
                   "height": 720.0, "name": "ReportSection", "ordinal": 0, "visualContainers": [], "width": 1280.0}
        w(report_json, json.dumps({
            "config": json.dumps({"version": "5.59", "themeCollection": {}, "activeSectionIndex": 0}),
            "layoutOptimization": 0, "resourcePackages": [], "sections": [section]}, indent=2) + "\n")
    return written


# =========================================================================== #
def main() -> int:
    measures = parse_measures(DAX_FILE)
    checks = validate(measures)
    width = max(len(n) for n, *_ in checks)
    print("\nModel validation")
    for n, ok, msg in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {n:<{width}}  {msg}")
    if not all(ok for _, ok, _ in checks):
        print("\nValidation failed: model not written.")
        return 1

    files = write_model(measures)
    leaked = [str(p) for p in files if cfg.PROXY_BRAND_CMS_NAME.split()[0].lower() in p.read_text(encoding="utf-8").lower()]
    tabs_ok = all(not re.search(r"(?m)^ +\S", p.read_text(encoding="utf-8")) for p in files if p.suffix == ".tmdl")
    print(f"  {'PASS' if not leaked else 'FAIL'}  {'no_proxy_name_in_model':<{width}}  {', '.join(leaked) or 'OK'}")
    print(f"  {'PASS' if tabs_ok else 'FAIL'}  {'tmdl_indentation_uses_tabs':<{width}}  {'OK' if tabs_ok else 'space-indented lines found'}")

    folders = sorted({m['displayfolder'].split(chr(92))[0] for m in measures})
    print(f"\nWrote {len(files)} files to {PBI.relative_to(ROOT)}/")
    print(f"  tables: {len(TABLES)} import + {len(CALC_TABLES) + 2} calculated | relationships: {len(RELATIONSHIPS)} | "
          f"roles: {len(ROLES)} | measures: {len(measures)}")
    print("  measure folders: " + ", ".join(f"{f} ({sum(m['displayfolder'].startswith(f) for m in measures)})" for f in folders))
    log = {"checks": [{"name": n, "pass": ok, "detail": d} for n, ok, d in checks],
           "measures": len(measures), "tables": [t["name"] for t in TABLES] + [t["name"] for t in CALC_TABLES]
           + [FIELD_PARAM["name"], "_Measures"], "relationships": len(RELATIONSHIPS), "roles": list(ROLES)}
    (PBI / "model_build_log.json").write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
    return 0 if not leaked and tabs_ok else 1


if __name__ == "__main__":
    sys.exit(main())
