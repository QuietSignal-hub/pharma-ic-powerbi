#!/usr/bin/env python3
"""
Phase 1b – Extract prescriber practice ZIP5 and RUCA (rural-urban) codes from
CMS "Medicare Part D Prescribers – by Provider" (one row per NPI per year).

Why: the by-Provider-and-Drug file has only city/state. Territory alignment in
Phase 3 is ZIP-based, as real pharma alignments are, and RUCA lets the report
test urban vs rural as a performance driver.

Output: data/raw/cms_partd_provider_geo_<year>.csv  (NPI, state, ZIP5, RUCA, RUCA desc)
        + a "provider_geo" section in data/extract_manifest.json

Usage:  python scripts/01b_extract_provider_geo.py [--years 2024 2023 2022] [--force]
"""
from __future__ import annotations

import argparse
import csv
import importlib
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as cfg  # noqa: E402

ext = importlib.import_module("01_extract_cms")  # reuse session, retries, sha256
log = logging.getLogger("extract_provider_geo")
PAGE_SIZE = 5000


def pull_year(session, year: int, force: bool, prior: dict | None) -> dict:
    uuid = cfg.CMS_PROVIDER_DATASETS[year]
    out = cfg.DATA_RAW / f"cms_partd_provider_geo_{year}.csv"
    headers = ext.get_json(session, f"{cfg.CMS_API_BASE}/{uuid}/data-viewer", {"size": 1})["meta"]["headers"]
    missing = set(cfg.CMS_PROVIDER_GEO_COLUMNS) - set(headers)
    if missing:
        raise RuntimeError(f"{year}: by-Provider schema lacks {sorted(missing)}")
    expected = int(ext.get_json(session, f"{cfg.CMS_API_BASE}/{uuid}/data/stats")["found_rows"])

    if (not force and out.exists() and prior and prior.get("passed")
            and prior.get("rows") == expected and prior.get("sha256") == ext.sha256(out)):
        log.info("%d: up to date, skipping", year)
        return prior

    tmp, offset, t0 = out.with_suffix(".csv.part"), 0, time.time()
    cols = ",".join(cfg.CMS_PROVIDER_GEO_COLUMNS)
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cfg.CMS_PROVIDER_GEO_COLUMNS)
        w.writeheader()
        while offset < expected:
            page = ext.get_json(session, f"{cfg.CMS_API_BASE}/{uuid}/data",
                                {"size": PAGE_SIZE, "offset": offset, "column": cols})
            if not page:
                break
            w.writerows({c: r.get(c, "") for c in cfg.CMS_PROVIDER_GEO_COLUMNS} for r in page)
            offset += len(page)
            if offset % 100000 < PAGE_SIZE:
                log.info("  %d  %8d / %d rows (%.0f rows/s)", year, offset, expected, offset / (time.time() - t0))
    tmp.replace(out)

    npis, dupes, rows, blank_zip = set(), 0, 0, 0
    with out.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rows += 1
            dupes += r["Prscrbr_NPI"] in npis
            npis.add(r["Prscrbr_NPI"])
            blank_zip += r["Prscrbr_Zip5"] == ""
    checks = {"row_count_matches_api": rows == expected, "npi_unique": dupes == 0}
    res = {"data_year": year, "dataset_uuid": uuid, "rows": rows, "expected_rows": expected,
           "rows_blank_zip5": blank_zip, "checks": checks, "passed": all(checks.values()),
           "output_file": str(out.relative_to(cfg.ROOT)), "sha256": ext.sha256(out),
           "extracted_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    log.info("%d: %d rows, blank zip %d, checks %s", year, rows, blank_zip, "PASSED" if res["passed"] else "FAILED")
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", type=int, nargs="+", default=sorted(cfg.CMS_PROVIDER_DATASETS, reverse=True))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    manifest = json.loads(cfg.EXTRACT_MANIFEST.read_text())
    section = manifest.setdefault("provider_geo", {"source": cfg.CMS_PROVIDER_DATASET_TITLE, "years": {}})
    session = ext.make_session()
    for y in args.years:
        section["years"][str(y)] = pull_year(session, y, args.force, section["years"].get(str(y)))
        cfg.EXTRACT_MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")  # save after each year
    ok = all(section["years"][str(y)]["passed"] for y in args.years)
    print("provider geo:", {y: section["years"][str(y)]["rows"] for y in args.years}, "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
