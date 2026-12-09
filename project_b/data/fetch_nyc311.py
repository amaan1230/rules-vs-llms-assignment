"""Download a reproducible sample of 2023 NYC 311 Service Requests from NYC Open Data.

Sampling: 24 fixed days (the 1st and 15th of every month of 2023), up to 1,000 requests per
day, ordered by unique_key so a day's sample is not biased to the hours after midnight.
The same query always returns the same rows, so the sample is reproducible.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import httpx
import pandas as pd
from dotenv import load_dotenv

logger = logging.getLogger(__name__)
_REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_REPO_ROOT / ".env")

NYC311_ENDPOINT = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
DATA_DIR = Path(__file__).resolve().parent
RAW_CSV = DATA_DIR / "nyc311_2023_raw.csv.gz"
META_JSON = DATA_DIR / "nyc311_2023_meta.json"

SELECTED_COLUMNS = [
    "unique_key", "created_date", "closed_date", "agency", "agency_name", "complaint_type",
    "descriptor", "location_type", "incident_zip", "incident_address", "city", "borough",
    "status", "resolution_description", "resolution_action_updated_date", "latitude", "longitude",
]
SAMPLE_DAYS = [f"2023-{m:02d}-{d:02d}" for m in range(1, 13) for d in (1, 15)]


def _get(params: dict, headers: dict, retries: int = 4) -> list[dict]:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            resp = httpx.get(NYC311_ENDPOINT, params=params, headers=headers, timeout=90)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # noqa: BLE001 - network retry
            last = exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f"NYC Open Data request failed: {last}")


def fetch_nyc311_2023(rows_per_day: int = 1_000, force: bool = False) -> Path:
    """Fetch the sample (skipped if already on disk unless force=True)."""
    if RAW_CSV.exists() and not force:
        return RAW_CSV
    headers: dict[str, str] = {}
    token = os.environ.get("NYC_OPEN_DATA_APP_TOKEN", "").strip()
    if token:
        headers["X-App-Token"] = token

    rows: list[dict] = []
    for day in SAMPLE_DAYS:
        start = f"{day}T00:00:00"
        end = (pd.Timestamp(day) + pd.Timedelta(days=1)).strftime("%Y-%m-%dT00:00:00")
        chunk = _get({
            "$select": ",".join(SELECTED_COLUMNS),
            "$where": f"created_date >= '{start}' AND created_date < '{end}'",
            "$order": "unique_key ASC",
            "$limit": rows_per_day,
        }, headers)
        logger.info("fetched %d rows for %s", len(chunk), day)
        rows.extend(chunk)

    total_2023: int | None
    try:  # the full-year count query is slow and sometimes times out on the public API
        total_2023 = int(_get({
            "$select": "count(*)",
            "$where": "created_date >= '2023-01-01T00:00:00' AND created_date < '2024-01-01T00:00:00'",
        }, headers, retries=2)[0]["count"])
    except Exception:  # noqa: BLE001
        total_2023 = None

    df = pd.DataFrame(rows)
    for col in SELECTED_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    df = df[SELECTED_COLUMNS]
    df.to_csv(RAW_CSV, index=False, compression="gzip")
    META_JSON.write_text(json.dumps({
        "source": "NYC Open Data - 311 Service Requests from 2010 to Present (erm2-nwe9)",
        "endpoint": NYC311_ENDPOINT,
        "total_2023_rows_on_nyc_open_data": total_2023,
        "sampled_rows": len(df),
        "sample_days": SAMPLE_DAYS,
        "rows_per_day_limit": rows_per_day,
        "columns": SELECTED_COLUMNS,
    }, indent=2), encoding="utf-8")
    return RAW_CSV


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(f"NYC 311 2023 sample at {fetch_nyc311_2023(force=True)}")
