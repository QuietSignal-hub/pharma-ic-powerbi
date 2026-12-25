#!/usr/bin/env python3
"""
Phase 1 – Extract CMS Medicare Part D "Prescribers by Provider and Drug" rows
for the respiratory maintenance-inhaler market basket, data years 2022-2024.

What it does
------------
1. Confirms the live API schema matches `config.CMS_EXPECTED_COLUMNS`.
2. Asks the API how many rows match the basket filter (the "expected" count).
3. Pages through the filtered rows (server-side filter: Gnrc_Name IN basket),
   streaming them straight to `data/raw/cms_partd_basket_<year>.csv`.
4. Validates each year: row count == expected, no duplicate prescriber x
   product keys, every row in the basket, schema intact.
5. Writes `data/extract_manifest.json` (committed) with counts and profiles
   (rows by brand / specialty / state) as an audit trail.

Scope: all specialties and all geographies are kept on purpose. Specialty
and state filters are applied in Phase 2 (02_clean_cms.py), so the dropped
volume can be measured and documented.

Raw files keep CMS values exactly as served (strings, blanks for suppressed
cells, real brand names). Renaming the proxy brand to "Respivra" happens in
Phase 2; raw data is gitignored and never report-facing.

Usage
-----
    python scripts/01_extract_cms.py                   # all years
    python scripts/01_extract_cms.py --years 2024      # one year
    python scripts/01_extract_cms.py --sample 12000    # quick test run
    python scripts/01_extract_cms.py --force           # re-download
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cfg  # noqa: E402

PAGE_SIZE = 5000          # the API silently caps larger requests
REQUEST_TIMEOUT = 180     # seconds; filtered queries on 28M rows can be slow
MAX_YEAR_ATTEMPTS = 2     # re-pull a year once if validation fails

log = logging.getLogger("extract_cms")


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def make_session() -> requests.Session:
    retry = Retry(
        total=6,
        backoff_factor=2,                       # 2, 4, 8, 16 ... seconds
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.headers["User-Agent"] = "pharma-ic-analytics-portfolio/1.0 (python-requests)"
    return s


def basket_filter_params() -> list[tuple[str, str]]:
    """Server-side filter: Gnrc_Name IN (basket generic names)."""
    params = [
        ("filter[basket][condition][path]", "Gnrc_Name"),
        ("filter[basket][condition][operator]", "IN"),
    ]
    params += [("filter[basket][condition][value][]", g) for g in cfg.BASKET_GENERIC_NAMES]
    return params


def get_json(session: requests.Session, url: str, params=None):
    r = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


# --------------------------------------------------------------------------- #
# Extraction steps
# --------------------------------------------------------------------------- #
def check_schema(session: requests.Session, uuid: str) -> dict:
    """Return dataset metadata; raise if columns differ from the expected list."""
    meta = get_json(session, f"{cfg.CMS_API_BASE}/{uuid}/data-viewer", {"size": 1})["meta"]
    headers = meta["headers"]
    if headers != cfg.CMS_EXPECTED_COLUMNS:
        missing = set(cfg.CMS_EXPECTED_COLUMNS) - set(headers)
        extra = set(headers) - set(cfg.CMS_EXPECTED_COLUMNS)
        raise RuntimeError(
            f"Schema drift for dataset {uuid}: missing={sorted(missing)} extra={sorted(extra)}"
        )
    return meta


def expected_row_count(session: requests.Session, uuid: str) -> tuple[int, int]:
    stats = get_json(session, f"{cfg.CMS_API_BASE}/{uuid}/data/stats", basket_filter_params())
    return int(stats["found_rows"]), int(stats["total_rows"])


def download_year(session, year: int, uuid: str, out_path: Path, target_rows: int) -> int:
    """Stream filtered rows to CSV. Advances the offset by rows actually received."""
    tmp_path = out_path.with_suffix(".csv.part")
    offset, written, t0 = 0, 0, time.time()
    with tmp_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=cfg.CMS_EXPECTED_COLUMNS, extrasaction="raise")
        writer.writeheader()
        while written < target_rows:
            size = min(PAGE_SIZE, target_rows - written)
            params = basket_filter_params() + [("size", str(size)), ("offset", str(offset))]
            page = get_json(session, f"{cfg.CMS_API_BASE}/{uuid}/data", params)
            if not page:
                break
            writer.writerows(page)
            offset += len(page)
            written += len(page)
            rate = written / max(time.time() - t0, 1e-9)
            log.info("  %d  %7d / %d rows  (%.0f rows/s)", year, written, target_rows, rate)
    tmp_path.replace(out_path)
    return written


def masked_brand(cms_brand: str) -> str:
    return f"{cfg.OUR_BRAND} (proxy)" if cms_brand == cfg.PROXY_BRAND_CMS_NAME else cms_brand


def validate_and_profile(path: Path, expected: int) -> dict:
    """Second pass over the written file: integrity checks plus profile counts."""
    keys: set[tuple] = set()
    dupes = 0
    rows = 0
    bad_basket = 0
    blank_claims = 0
    by_brand, by_generic, by_spec, by_state = Counter(), Counter(), Counter(), Counter()
    claims_by_brand: Counter = Counter()
    basket = set(cfg.BASKET_GENERIC_NAMES)

    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != cfg.CMS_EXPECTED_COLUMNS:
            raise RuntimeError(f"{path.name}: header mismatch")
        for row in reader:
            rows += 1
            k = tuple(row[c] for c in cfg.CMS_ROW_KEY)
            if k in keys:
                dupes += 1
            keys.add(k)
            if row["Gnrc_Name"] not in basket:
                bad_basket += 1
            brand = masked_brand(row["Brnd_Name"])  # manifest is committed: never expose the proxy name
            by_brand[brand] += 1
            by_generic[row["Gnrc_Name"]] += 1
            by_spec[row["Prscrbr_Type"]] += 1
            by_state[row["Prscrbr_State_Abrvtn"]] += 1
            if row["Tot_Clms"] == "":
                blank_claims += 1
            else:
                claims_by_brand[brand] += int(float(row["Tot_Clms"]))

    checks = {
        "row_count_matches_api": rows == expected,
        "no_duplicate_keys": dupes == 0,
        "all_rows_in_basket": bad_basket == 0,
        "tot_clms_never_blank": blank_claims == 0,
    }
    return {
        "rows": rows,
        "expected_rows": expected,
        "duplicate_keys": dupes,
        "rows_outside_basket": bad_basket,
        "rows_blank_tot_clms": blank_claims,
        "distinct_prescribers": len({k[0] for k in keys}),
        "checks": checks,
        "passed": all(checks.values()),
        "rows_by_brand": dict(by_brand.most_common()),
        "tot_clms_by_brand": dict(claims_by_brand.most_common()),
        "rows_by_generic": dict(by_generic.most_common()),
        "rows_by_specialty": dict(by_spec.most_common()),
        "rows_by_state": dict(sorted(by_state.items())),
    }


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def extract_year(session, year: int, sample: int | None, force: bool, manifest: dict) -> dict:
    ds = cfg.CMS_DATASETS[year]
    uuid = ds["uuid"]
    suffix = f"_sample{sample}" if sample else ""
    out_path = cfg.DATA_RAW / f"cms_partd_basket_{year}{suffix}.csv"

    meta = check_schema(session, uuid)
    found, total = expected_row_count(session, uuid)
    target = min(found, sample) if sample else found
    log.info("%d: dataset %s | basket rows %d of %d total | target %d",
             year, uuid, found, total, target)

    prior = manifest.get("years", {}).get(str(year))
    if (not sample and not force and out_path.exists() and prior
            and prior.get("passed") and prior.get("rows") == found
            and prior.get("sha256") == sha256(out_path)):
        log.info("%d: up to date (%s), skipping. Use --force to re-download.", year, out_path.name)
        return prior

    for attempt in range(1, MAX_YEAR_ATTEMPTS + 1):
        written = download_year(session, year, uuid, out_path, target)
        result = validate_and_profile(out_path, target)
        if result["passed"]:
            break
        log.warning("%d: validation failed on attempt %d: %s", year, attempt, result["checks"])
    log.info("%d: wrote %d rows -> %s | checks %s", year, written, out_path.name,
             "PASSED" if result["passed"] else "FAILED")

    result.update({
        "data_year": year,
        "dataset_uuid": uuid,
        "source_file": meta.get("data_file_name", ds["source_file"]),
        "api_total_rows": total,
        "api_basket_rows": found,
        "sample_limit": sample,
        "output_file": str(out_path.relative_to(cfg.ROOT)),
        "file_bytes": out_path.stat().st_size,
        "sha256": sha256(out_path),
        "extracted_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", type=int, nargs="+", default=sorted(cfg.CMS_DATASETS))
    ap.add_argument("--sample", type=int, default=None,
                    help="Only pull the first N basket rows per year (test mode; not written to the manifest).")
    ap.add_argument("--force", action="store_true", help="Re-download even if the file is current.")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    cfg.DATA_RAW.mkdir(parents=True, exist_ok=True)

    unknown = set(args.years) - set(cfg.CMS_DATASETS)
    if unknown:
        ap.error(f"No dataset configured for years {sorted(unknown)}")

    manifest = json.loads(cfg.EXTRACT_MANIFEST.read_text()) if cfg.EXTRACT_MANIFEST.exists() else {}
    session = make_session()
    results = {}
    for year in args.years:
        results[year] = extract_year(session, year, args.sample, args.force, manifest)

    if not args.sample:
        manifest.setdefault("years", {})
        manifest["years"].update({str(y): r for y, r in results.items()})
        manifest["source"] = {
            "dataset": cfg.CMS_DATASET_TITLE,
            "publisher": "Centers for Medicare & Medicaid Services (CMS)",
            "catalog": cfg.CMS_CATALOG_URL,
            "api_base": cfg.CMS_API_BASE,
            "filter": {"field": "Gnrc_Name", "operator": "IN", "values": cfg.BASKET_GENERIC_NAMES},
        }
        cfg.EXTRACT_MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
        log.info("Manifest written -> %s", cfg.EXTRACT_MANIFEST.relative_to(cfg.ROOT))

    print("\n=== Extraction summary ===")
    print(f"{'Year':<6}{'Rows':>10}{'Expected':>10}{'Prescribers':>13}  Checks")
    for y, r in results.items():
        print(f"{y:<6}{r['rows']:>10,}{r['expected_rows']:>10,}{r['distinct_prescribers']:>13,}  "
              f"{'PASS' if r['passed'] else 'FAIL ' + str(r['checks'])}")
    return 0 if all(r["passed"] for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
