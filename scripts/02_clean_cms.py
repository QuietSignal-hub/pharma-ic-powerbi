#!/usr/bin/env python3
"""
Phase 2 – Clean the raw CMS extract into model-ready tables.

Inputs : data/raw/cms_partd_basket_<year>.csv   (Phase 1, checksums in the manifest)
Outputs: data/processed/
    fact_rx_annual.parquet   year x prescriber x product: TRx, fills, cost      (real CMS)
    dim_prescriber.parquet   one row per prescriber, latest attributes, decile  (real CMS + derived)
    dim_product.csv          one row per product: class, molecule, type         (real CMS + design)
    cleaning_log.json        filter waterfall, validation results, decile profile

Rules (see docs/assumptions.md §2):
  1. Raw files must match the Phase 1 manifest checksums.
  2. Prescriber attributes (name, city, state, specialty) come from the most
     recent year the NPI appears, and apply to all years (stable universe).
  3. Keep prescribers whose latest state is in the 50 states + DC.
  4. Keep prescribers whose latest specialty is a target specialty.
  5. Map CMS brands to report-facing products; the proxy brand becomes
     "Respivra". Unknown brands stop the run.
  6. Practice ZIP5 + RUCA come from CMS by-Provider for the attribute year
     (fallback: nearest other year), for ZIP-based territory alignment.
  7. Deciles: volume-based on market (basket) TRx in DECILE_YEAR. Decile 10
     holds the top writers making up ~10% of volume; 0 = no TRx that year.

Usage:  python scripts/02_clean_cms.py
"""
from __future__ import annotations

import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cfg  # noqa: E402

log = logging.getLogger("clean_cms")

NUMERIC_COLS = {
    "Tot_Clms": "int64",
    "Tot_30day_Fills": "float64",
    "Tot_Day_Suply": "int64",
    "Tot_Drug_Cst": "float64",
}
ATTR_COLS = [
    "Prscrbr_Last_Org_Name", "Prscrbr_First_Name", "Prscrbr_City",
    "Prscrbr_State_Abrvtn", "Prscrbr_State_FIPS", "Prscrbr_Type", "Prscrbr_Type_Src",
]


# --------------------------------------------------------------------------- #
# Load
# --------------------------------------------------------------------------- #
def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_raw() -> pd.DataFrame:
    manifest = json.loads(cfg.EXTRACT_MANIFEST.read_text())
    frames = []
    for year in sorted(cfg.CMS_DATASETS):
        meta = manifest["years"][str(year)]
        path = cfg.ROOT / meta["output_file"]
        if sha256(path) != meta["sha256"]:
            raise RuntimeError(f"{path.name} does not match the Phase 1 manifest; re-run 01_extract_cms.py")
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        if len(df) != meta["rows"]:
            raise RuntimeError(f"{path.name}: {len(df)} rows, manifest says {meta['rows']}")
        df.insert(0, "year", year)
        frames.append(df)
        log.info("Loaded %s: %d rows (checksum OK)", path.name, len(df))
    raw = pd.concat(frames, ignore_index=True)

    for col, dtype in NUMERIC_COLS.items():
        raw[col] = pd.to_numeric(raw[col], errors="raise").astype(dtype)
    raw["Tot_Benes"] = pd.to_numeric(raw["Tot_Benes"].replace("", np.nan)).astype("Int64")
    return raw


# --------------------------------------------------------------------------- #
# Transform
# --------------------------------------------------------------------------- #
def latest_attributes(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per NPI with attributes from its most recent year."""
    per_year = raw.drop_duplicates(["Prscrbr_NPI", "year"])  # attrs are constant within an NPI-year
    latest = (per_year.sort_values("year")
              .groupby("Prscrbr_NPI", as_index=False).tail(1)
              .set_index("Prscrbr_NPI")[ATTR_COLS + ["year"]]
              .rename(columns={"year": "attr_year"}))
    years = per_year.groupby("Prscrbr_NPI")["year"].agg(first_year="min", last_year="max", n_years="nunique")
    return latest.join(years)


def urbanicity(ruca: pd.Series) -> pd.Series:
    """Collapse RUCA codes (1-10) into the four standard USDA groups."""
    code = pd.to_numeric(ruca, errors="coerce").fillna(99).astype(float).apply(np.floor)
    return pd.Series(np.select([code <= 3, code <= 6, code <= 9, code == 10],
                               ["Metropolitan", "Micropolitan", "Small town", "Rural"], "Unknown"),
                     index=ruca.index)


def attach_geo(attrs: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Add practice ZIP5 and RUCA from the CMS by-Provider file of the NPI's attribute year.

    Fallback: the most recent other year in which the NPI has a ZIP.
    """
    manifest = json.loads(cfg.EXTRACT_MANIFEST.read_text())
    geo_meta = manifest.get("provider_geo", {}).get("years", {})
    lookups = {}
    for year in sorted(cfg.CMS_PROVIDER_DATASETS):
        meta = geo_meta.get(str(year))
        if not meta or not meta.get("passed"):
            raise RuntimeError(f"Provider geo for {year} missing; run 01b_extract_provider_geo.py")
        path = cfg.ROOT / meta["output_file"]
        if sha256(path) != meta["sha256"]:
            raise RuntimeError(f"{path.name} does not match the manifest")
        g = pd.read_csv(path, dtype=str, keep_default_na=False)
        # CMS serves some ZIPs as numbers: leading zeros are lost (04096 -> "4096"). Restore them.
        z = g["Prscrbr_Zip5"].str.strip()
        g["Prscrbr_Zip5"] = z.where(~z.str.fullmatch(r"\d{3,4}"), z.str.zfill(5))
        g = g[g["Prscrbr_Zip5"].str.fullmatch(r"\d{5}")]
        lookups[year] = g.set_index("Prscrbr_NPI")

    out = attrs.copy()
    for c in ["zip5", "ruca", "geo_state", "geo_year"]:
        out[c] = pd.Series(pd.NA, index=out.index, dtype="object")
    # Preference order per NPI: attr_year first, then other years newest -> oldest.
    passes = [(y, True) for y in lookups] + [(y, False) for y in sorted(lookups, reverse=True)]
    for year, primary in passes:
        need = out["zip5"].isna() & (out["attr_year"].eq(year) if primary else True)
        idx = out.index[need].intersection(lookups[year].index)
        if len(idx):
            src = lookups[year].loc[idx]
            out.loc[idx, "zip5"] = src["Prscrbr_Zip5"].values
            out.loc[idx, "ruca"] = src["Prscrbr_RUCA"].values
            out.loc[idx, "geo_state"] = src["Prscrbr_State_Abrvtn"].values
            out.loc[idx, "geo_year"] = year
    stats = {
        "npis": int(len(out)),
        "zip_matched": int(out["zip5"].notna().sum()),
        "zip_from_attr_year": int((out["geo_year"] == out["attr_year"]).sum()),
        "state_agrees_with_drug_file": int((out["geo_state"] == out["Prscrbr_State_Abrvtn"]).sum()),
    }
    return out, stats


def build_dim_product() -> pd.DataFrame:
    rows = []
    for cms_brand, (name, ptype) in cfg.PRODUCT_CATALOG.items():
        rows.append({"cms_brand": cms_brand, "product_name": name, "product_type": ptype})
    dp = pd.DataFrame(rows)
    return dp


def map_products(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    unknown = sorted(set(df["Brnd_Name"]) - set(cfg.PRODUCT_CATALOG))
    if unknown:
        raise RuntimeError(f"Brands missing from config.PRODUCT_CATALOG: {unknown}")

    pairs = df[["Brnd_Name", "Gnrc_Name"]].drop_duplicates()
    pairs = pairs.merge(build_dim_product(), left_on="Brnd_Name", right_on="cms_brand")
    basket = pd.DataFrame.from_dict(cfg.MARKET_BASKET, orient="index").rename_axis("Gnrc_Name").reset_index()
    pairs = pairs.merge(basket, on="Gnrc_Name", validate="many_to_one")
    pairs["is_our_brand"] = pairs["Brnd_Name"].eq(cfg.PROXY_BRAND_CMS_NAME)

    # Stable ordering: our brand, then class order, then brands before generics, then name.
    type_rank = {"Brand": 0, "Branded generic": 1, "Generic": 2}
    pairs["_c"] = pairs["therapeutic_class"].map(cfg.CLASS_ORDER.index)
    pairs["_t"] = pairs["product_type"].map(type_rank)
    pairs = pairs.sort_values(["is_our_brand", "_c", "_t", "product_name"],
                              ascending=[False, True, True, True]).reset_index(drop=True)
    pairs["product_id"] = np.arange(1, len(pairs) + 1)
    pairs["sort_order"] = pairs["product_id"]
    pairs["competitive_segment"] = np.where(
        pairs["is_our_brand"], cfg.OUR_BRAND,
        np.where(pairs["therapeutic_class"].eq(cfg.CLASS_ORDER[0]), "Triple competitor",
                 pairs["therapeutic_class"] + " competitor"))
    pairs = pairs.rename(columns={"Gnrc_Name": "generic_name"})

    dim = pairs[["product_id", "product_name", "product_type", "generic_name", "molecule_family",
                 "therapeutic_class", "competitive_segment", "is_our_brand", "sort_order"]]
    key = pairs.set_index(["Brnd_Name", "generic_name"])["product_id"]
    df = df.join(key, on=["Brnd_Name", "Gnrc_Name"])
    return df, dim


def assign_deciles(trx: pd.Series) -> pd.Series:
    """Volume-based deciles: ascending cumulative share of TRx -> ceil(share*10).

    Decile 10 = the highest writers who together hold the top ~10% of volume.
    Prescribers with zero TRx get decile 0.
    """
    out = pd.Series(0, index=trx.index, dtype="int64")
    pos = trx[trx > 0].sort_values(kind="mergesort")
    cum = pos.cumsum() / pos.sum()
    out.loc[pos.index] = np.clip(np.ceil(cum * 10).astype("int64"), 1, 10)
    return out


# --------------------------------------------------------------------------- #
# Waterfall bookkeeping
# --------------------------------------------------------------------------- #
def snapshot(df: pd.DataFrame, step: str) -> list[dict]:
    rows = []
    for year, g in df.groupby("year"):
        ours = g.loc[g["Brnd_Name"].eq(cfg.PROXY_BRAND_CMS_NAME), "Tot_Clms"].sum()
        rows.append({
            "step": step, "year": int(year), "rows": int(len(g)),
            "prescribers": int(g["Prscrbr_NPI"].nunique()),
            "market_trx": int(g["Tot_Clms"].sum()), "respivra_trx": int(ours),
        })
    return rows


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    cfg.DATA_PROCESSED.mkdir(parents=True, exist_ok=True)

    raw = load_raw()
    attrs, geo_stats = attach_geo(latest_attributes(raw))
    df = raw.drop(columns=ATTR_COLS).join(attrs[["Prscrbr_State_Abrvtn", "Prscrbr_Type"]], on="Prscrbr_NPI")

    waterfall = snapshot(df, "0. Raw basket extract (all specialties, all geographies)")

    in_geo = df["Prscrbr_State_Abrvtn"].isin(cfg.US_STATES_DC)
    dropped_geo = df.loc[~in_geo].groupby("Prscrbr_State_Abrvtn")["Tot_Clms"].sum().sort_values(ascending=False)
    df = df[in_geo]
    waterfall += snapshot(df, "1. Keep 50 states + DC (latest practice state)")

    in_spec = df["Prscrbr_Type"].isin(cfg.TARGET_SPECIALTIES)
    dropped_spec = df.loc[~in_spec].groupby("Prscrbr_Type")["Tot_Clms"].sum().sort_values(ascending=False)
    df = df[in_spec]
    waterfall += snapshot(df, "2. Keep target specialties (latest specialty)")

    df, dim_product = map_products(df)

    # ---- Fact ------------------------------------------------------------- #
    fact = pd.DataFrame({
        "year": df["year"].astype("int16"),
        "npi": df["Prscrbr_NPI"],
        "product_id": df["product_id"].astype("int16"),
        "trx": df["Tot_Clms"],
        "fills_30day": df["Tot_30day_Fills"].round(1),
        "days_supply": df["Tot_Day_Suply"],
        "drug_cost": df["Tot_Drug_Cst"].round(2),
        "benes": df["Tot_Benes"],
        "benes_suppressed": df["Tot_Benes"].isna(),
    }).sort_values(["year", "npi", "product_id"]).reset_index(drop=True)

    # ---- Prescriber dimension ------------------------------------------- #
    keep_npis = fact["npi"].unique()
    dp = attrs.loc[keep_npis].copy()
    our_id = int(dim_product.loc[dim_product["is_our_brand"], "product_id"].iloc[0])
    dy = fact[fact["year"].eq(cfg.DECILE_YEAR)]
    mkt = dy.groupby("npi")["trx"].sum().reindex(dp.index, fill_value=0)
    ours = dy[dy["product_id"].eq(our_id)].groupby("npi")["trx"].sum().reindex(dp.index, fill_value=0)

    dim_prescriber = pd.DataFrame({
        "npi": dp.index,
        "last_name": dp["Prscrbr_Last_Org_Name"].str.title().values,
        "first_name": dp["Prscrbr_First_Name"].str.title().values,
        "city": dp["Prscrbr_City"].str.title().values,
        "state": dp["Prscrbr_State_Abrvtn"].values,
        "state_fips": dp["Prscrbr_State_FIPS"].values,
        "zip5": dp["zip5"].values,
        "zip3": dp["zip5"].str[:3].values,
        "ruca": dp["ruca"].values,
        "urbanicity": urbanicity(dp["ruca"]).values,
        "specialty": dp["Prscrbr_Type"].str.replace("Allergy/ Immunology", "Allergy/Immunology").values,
        "specialty_group": dp["Prscrbr_Type"].map(cfg.TARGET_SPECIALTIES).values,
        "specialty_source": dp["Prscrbr_Type_Src"].values,
        "attr_year": dp["attr_year"].astype("int16").values,
        "first_year": dp["first_year"].astype("int16").values,
        "last_year": dp["last_year"].astype("int16").values,
        "n_years_active": dp["n_years"].astype("int8").values,
        f"market_trx_{cfg.DECILE_YEAR}": mkt.values,
        f"respivra_trx_{cfg.DECILE_YEAR}": ours.values,
    })
    dim_prescriber[f"respivra_share_{cfg.DECILE_YEAR}"] = np.where(
        mkt.values > 0, (ours.values / np.maximum(mkt.values, 1)).round(4), np.nan)
    dim_prescriber[f"decile_{cfg.DECILE_YEAR}"] = assign_deciles(mkt).values
    # Pareto + targeting helpers (precomputed: RANKX over 200K rows is slow as a calculated column)
    y = cfg.DECILE_YEAR
    writers = ours[ours > 0].sort_values(ascending=False, kind="mergesort")
    rank = pd.Series(np.arange(1, len(writers) + 1), index=writers.index)
    dim_prescriber[f"respivra_rank_{y}"] = rank.reindex(dp.index).astype("Int64").values
    dim_prescriber[f"respivra_writer_pctile_{y}"] = np.ceil(rank / len(writers) * 100).reindex(dp.index).astype("Int64").values
    national_share = ours.sum() / mkt.sum()
    dim_prescriber[f"opportunity_trx_{y}"] = np.maximum(0, np.round(mkt.values * national_share - ours.values)).astype("int64")
    dim_prescriber = dim_prescriber.sort_values("npi").reset_index(drop=True)

    # ---- Validation ------------------------------------------------------ #
    final = {r["year"]: r for r in waterfall if r["step"].startswith("2.")}
    trx_by_year = fact.groupby("year")["trx"].sum()
    dec_col = f"decile_{cfg.DECILE_YEAR}"
    dec = dim_prescriber.groupby(dec_col).agg(
        prescribers=("npi", "size"), market_trx=(f"market_trx_{cfg.DECILE_YEAR}", "sum"))
    dec["volume_share"] = (dec["market_trx"] / dec["market_trx"].sum()).round(4)

    string_cols = [c for c in dim_prescriber.columns if dim_prescriber[c].dtype == object]
    proxy_hits = int(sum(dim_product[c].astype(str).str.contains("Trelegy", case=False).sum()
                         for c in dim_product.columns)
                     + sum(dim_prescriber[c].astype(str).str.contains("Trelegy", case=False).sum()
                           for c in string_cols))
    checks = {
        "fact_trx_equals_waterfall": all(int(trx_by_year[y]) == final[y]["market_trx"] for y in final),
        "fact_key_unique": not fact.duplicated(["year", "npi", "product_id"]).any(),
        "every_fact_npi_in_dim": bool(fact["npi"].isin(dim_prescriber["npi"]).all()),
        "every_fact_product_in_dim": bool(fact["product_id"].isin(dim_product["product_id"]).all()),
        "dim_prescriber_npi_unique": bool(dim_prescriber["npi"].is_unique),
        "all_states_us_dc": bool(dim_prescriber["state"].isin(cfg.US_STATES_DC).all()),
        "all_specialties_mapped": bool(dim_prescriber["specialty_group"].notna().all()),
        "deciles_1_to_10_each_about_10pct": bool(dec.loc[dec.index > 0, "volume_share"].between(0.08, 0.12).all()),
        "no_proxy_name_in_outputs": proxy_hits == 0,
        "zip5_coverage_at_least_99pct": bool(dim_prescriber["zip5"].notna().mean() >= 0.99),
        "exactly_one_our_brand": int(dim_product["is_our_brand"].sum()) == 1,
    }
    passed = all(checks.values())

    # ---- Write ----------------------------------------------------------- #
    fact.to_parquet(cfg.DATA_PROCESSED / "fact_rx_annual.parquet", index=False, compression="gzip")
    dim_prescriber.to_parquet(cfg.DATA_PROCESSED / "dim_prescriber.parquet", index=False, compression="gzip")
    dim_product.to_csv(cfg.DATA_PROCESSED / "dim_product.csv", index=False)

    wf = pd.DataFrame(waterfall)
    wf["respivra_share"] = (wf["respivra_trx"] / wf["market_trx"]).round(4)
    logd = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "passed": passed,
        "checks": checks,
        "waterfall": wf.to_dict(orient="records"),
        "dropped_trx_by_state_code": {k: int(v) for k, v in dropped_geo.items()},
        "dropped_trx_by_specialty_top25": {k: int(v) for k, v in dropped_spec.head(25).items()},
        "geo_match": {**geo_stats, "in_universe_with_zip": int(dim_prescriber["zip5"].notna().sum()),
                      "urbanicity_counts": dim_prescriber["urbanicity"].value_counts().to_dict()},
        "decile_profile": {int(k): {kk: (float(vv) if kk == "volume_share" else int(vv))
                                    for kk, vv in row.items()} for k, row in dec.iterrows()},
        "outputs": {
            "fact_rx_annual.parquet": int(len(fact)),
            "dim_prescriber.parquet": int(len(dim_prescriber)),
            "dim_product.csv": int(len(dim_product)),
        },
    }
    (cfg.DATA_PROCESSED / "cleaning_log.json").write_text(json.dumps(logd, indent=2) + "\n")

    # ---- Report ---------------------------------------------------------- #
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 10)
    pd.set_option("display.max_colwidth", 60)
    print("\n=== Filter waterfall ===")
    print(wf.pivot(index="step", columns="year", values="market_trx").map("{:,.0f}".format))
    print("\nRespivra share by step:")
    print(wf.pivot(index="step", columns="year", values="respivra_share").map("{:.2%}".format))
    print(f"\n=== Decile profile ({cfg.DECILE_YEAR} market TRx) ===")
    print(dec.to_string())
    print("\n=== Outputs ===")
    for k, v in logd["outputs"].items():
        print(f"  {k:<26}{v:>10,} rows")
    print("\n=== Checks ===")
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
