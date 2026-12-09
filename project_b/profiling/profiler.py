"""Task 1: profile the raw 2023 NYC 311 sample for quality problems that already exist.

Every finding carries a count, a rate and real example rows. Output:
results/project_b_raw_profile.json
"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd

from project_b.common import (
    EMAIL_RE, NYC_LAT, NYC_LON, PHONE_RE, RESULTS_DIR, load_raw, zip_borough_ok,
)

CLOSING_RE = r"(?:has been closed|closed this complaint|took action to fix|cleaned the location|collected the requested|issued a summons|repaired|completed)"
PENDING_RE = r"(?:still open|will be|is reviewing|has received your complaint|check back later|further investigation is required)"
MOJIBAKE_RE = r"(?:â€|â\u0080|Ã.|â[^\w\s]|â\x80)"


def _finding(df: pd.DataFrame, mask: pd.Series, cols: list[str], note: str = "", n: int = 3) -> dict[str, Any]:
    mask = mask.fillna(False).astype(bool)
    return {
        "count": int(mask.sum()),
        "pct": round(100.0 * float(mask.mean()), 3),
        "note": note,
        "examples": df.loc[mask.values, cols].head(n).fillna("").to_dict("records"),
    }


def profile_nyc311_raw() -> dict[str, Any]:
    df = load_raw()
    meta_path = RESULTS_DIR.parent / "project_b" / "data" / "nyc311_2023_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

    created = pd.to_datetime(df["created_date"], errors="coerce", format="ISO8601")
    closed = pd.to_datetime(df["closed_date"], errors="coerce", format="ISO8601")
    lat = pd.to_numeric(df["latitude"], errors="coerce")
    lon = pd.to_numeric(df["longitude"], errors="coerce")
    status = df["status"].fillna("").str.strip()
    res = df["resolution_description"].fillna("")
    free_text = df["descriptor"].fillna("") + " " + res
    zip_ok = pd.Series([zip_borough_ok(z, b) for z, b in zip(df["incident_zip"], df["borough"])])
    zip_s = df["incident_zip"].fillna("").str.strip()
    duration_h = (closed - created).dt.total_seconds() / 3600

    addr = df["incident_address"].fillna("").str.upper().str.replace(r"\s+", " ", regex=True).str.strip()
    tmp = df.assign(_addr=addr, _created=created).sort_values("_created")
    tmp = tmp[tmp["_addr"] != ""]
    grp = tmp.groupby(["_addr", "complaint_type", "descriptor"], dropna=False)["_created"]
    gap_min = grp.diff().dt.total_seconds() / 60
    near_dup_idx = tmp.index[(gap_min <= 10).fillna(False).values]
    near_dup = pd.Series(False, index=df.index)
    near_dup.loc[near_dup_idx] = True

    issues = {
        "closed_before_created": _finding(
            df, closed < created, ["unique_key", "agency", "created_date", "closed_date", "status"]),
        "zero_duration_closed_same_second": _finding(
            df, (closed == created), ["unique_key", "agency", "complaint_type", "created_date", "closed_date"],
            "closed in the same second it was created: auto-closed records that would distort time-to-resolve dashboards"),
        "duration_over_365_days": _finding(
            df, duration_h > 24 * 365, ["unique_key", "agency", "created_date", "closed_date"]),
        "closed_status_without_closed_date": _finding(
            df, (status == "Closed") & closed.isna(), ["unique_key", "agency", "status", "closed_date"]),
        "open_status_with_closed_date": _finding(
            df, status.isin(["Open", "In Progress", "Assigned", "Pending", "Started"]) & closed.notna(),
            ["unique_key", "agency", "status", "closed_date"]),
        "status_unspecified": _finding(
            df, status == "Unspecified", ["unique_key", "agency", "status", "resolution_description"]),
        "borough_unspecified": _finding(
            df, df["borough"].fillna("").str.upper().isin(["", "UNSPECIFIED"]),
            ["unique_key", "agency", "borough", "incident_zip", "complaint_type"]),
        "zip_missing": _finding(df, zip_s == "", ["unique_key", "agency", "complaint_type", "borough"]),
        "zip_not_5_digit_nyc": _finding(
            df, (zip_s != "") & ~zip_s.str.fullmatch(r"1[01]\d{3}"), ["unique_key", "incident_zip", "borough"]),
        "zip_borough_mismatch": _finding(
            df, zip_ok == False, ["unique_key", "incident_zip", "borough", "city"],  # noqa: E712
            "ZIP prefix belongs to a different borough (USPS ranges)"),
        "lat_lon_missing": _finding(df, lat.isna() | lon.isna(), ["unique_key", "agency", "complaint_type", "incident_address"]),
        "lat_lon_outside_nyc": _finding(
            df, lat.notna() & ((lat < NYC_LAT[0]) | (lat > NYC_LAT[1]) | (lon < NYC_LON[0]) | (lon > NYC_LON[1])),
            ["unique_key", "latitude", "longitude", "borough"]),
        "duplicate_unique_key": _finding(df, df["unique_key"].duplicated(keep=False), ["unique_key", "created_date"]),
        "near_duplicate_requests_10min": _finding(
            df, near_dup, ["unique_key", "created_date", "incident_address", "complaint_type", "descriptor"],
            "same address + complaint + descriptor within 10 minutes; many are genuine repeat callers"),
        "descriptor_missing": _finding(df, df["descriptor"].isna(), ["unique_key", "agency", "complaint_type"]),
        "resolution_missing": _finding(df, df["resolution_description"].isna(), ["unique_key", "agency", "status"]),
        "closed_but_text_says_pending": _finding(
            df, (status == "Closed") & res.str.contains(PENDING_RE, case=False, regex=True),
            ["unique_key", "agency", "status", "resolution_description"],
            "includes HPD's 'original complaint is still open' template: closed duplicates of an open complaint"),
        "open_but_text_says_done": _finding(
            df, (status != "Closed") & res.str.contains(CLOSING_RE, case=False, regex=True),
            ["unique_key", "agency", "status", "resolution_description"]),
        "mojibake_in_text": _finding(
            df, res.str.contains(MOJIBAKE_RE, regex=True), ["unique_key", "agency", "resolution_description"],
            "UTF-8 apostrophe decoded as Latin-1 ('Transportationâs')"),
        "phone_number_in_free_text": _finding(
            df, free_text.str.contains(PHONE_RE, regex=True), ["unique_key", "agency", "resolution_description"],
            "all hits are agency hotline numbers inside templates, not personal data: a false-positive trap for PII regexes"),
        "email_in_free_text": _finding(df, free_text.str.contains(EMAIL_RE, regex=True), ["unique_key", "agency", "resolution_description"]),
    }

    agency_nulls = (
        df.assign(desc_null=df["descriptor"].isna(), res_null=df["resolution_description"].isna(),
                  zip_null=df["incident_zip"].isna(), geo_null=lat.isna())
        .groupby("agency")
        .agg(rows=("unique_key", "count"), descriptor_null=("desc_null", "mean"),
             resolution_null=("res_null", "mean"), zip_null=("zip_null", "mean"), latlon_null=("geo_null", "mean"))
        .round(3).sort_values("rows", ascending=False).reset_index()
    )
    report = {
        "dataset_meta": meta,
        "sampled_rows": len(df),
        "unique_agencies": int(df["agency"].nunique()),
        "unique_complaint_types": int(df["complaint_type"].nunique()),
        "unique_descriptors": int(df["descriptor"].nunique()),
        "unique_resolution_texts": int(df["resolution_description"].nunique()),
        "null_rate_by_column": df.isna().mean().round(4).to_dict(),
        "status_counts": status.value_counts().to_dict(),
        "real_issues": issues,
        "agency_null_rates": agency_nulls.to_dict("records"),
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "project_b_raw_profile.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = profile_nyc311_raw()
    for k, v in rep["real_issues"].items():
        print(f"{k:40s} {v['count']:6d} {v['pct']:7.3f}%")
