"""Detector family (a): declarative rules and schema checks.

Each rule reads the data contract in project_b/common.py (or a reviewed allowlist exported
from the reference split) and returns alerts that name the row, column, observed value and
the expectation it violated. No training, no randomness, no network.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from project_b.common import (
    BOROUGH_ZIP_PREFIXES, CONTRACT_COLUMNS, DATE_COLUMNS, EMAIL_RE, ISO_DATE_RE,
    MAX_AGENCY_NULL_RATE, NAME_RE, NYC_LAT, NYC_LON, PHONE_RE, PROBLEM_TYPES, Alert,
    DetectionResult, zip_borough_ok,
)

D = "rules"
CLOSING_RE = re.compile(
    r"took action to fix|has been closed|closed this complaint|cleaned the location|collected the requested"
    r"|issued a summons|repaired the|completed the work|were issued|no violations were issued", re.I)
PENDING_RE = re.compile(
    r"will be assigned|is pending|pending inspection|will visit|is reviewing|has received your complaint"
    r"|check back later|further investigation is required|will contact you", re.I)
# known agency contact details that legitimately appear in templates (reviewed allowlist)
PII_ALLOWLIST_RE = re.compile(r"212-639-9675|\(212\) 487-4110|\(212\) 676-1600|@health\.nyc\.gov|@[a-z]+\.nyc\.gov", re.I)
ADDR_NORMALISE = [(r"\bSTREET\b", "ST"), (r"\bAVENUE\b", "AVE"), (r"\bROAD\b", "RD"), (r"\bPLACE\b", "PL"), (r"\bBOULEVARD\b", "BLVD")]


@dataclass
class RuleReference:
    """Reviewed allowlist exported once from the reference split (a contract, not a model)."""

    allowed_pairs: set[tuple[str, str]]

    @classmethod
    def from_frame(cls, ref: pd.DataFrame) -> "RuleReference":
        pairs = ref.dropna(subset=["descriptor"])[["complaint_type", "descriptor"]].drop_duplicates()
        return cls({(c, d) for c, d in pairs.itertuples(index=False)})


def _res(pt: str) -> DetectionResult:
    return DetectionResult(pt, D)


def _col(df: pd.DataFrame, name: str) -> pd.Series | None:
    return df[name] if name in df.columns else None


def check_columns(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("a_column_renamed_or_dropped")
    missing = [c for c in CONTRACT_COLUMNS if c not in df.columns]
    extra = [c for c in df.columns if c not in CONTRACT_COLUMNS]
    if missing or extra:
        r.add(Alert(r.problem_type, D, f"schema mismatch: missing {missing}, unexpected {extra}",
                    column=",".join(missing + extra), observed=str(extra), expected=str(missing)))
    return r


def check_types(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("b_column_type_change")
    for col, typ in CONTRACT_COLUMNS.items():
        if col not in df.columns:
            continue
        s = df[col]
        bad = None
        if typ == "float" and not pd.api.types.is_float_dtype(s):
            bad = str(s.dtype)
        elif typ == "zip5":
            vals = s.dropna()
            if not pd.api.types.is_object_dtype(s) and not pd.api.types.is_string_dtype(s):
                bad = str(s.dtype)
            elif len(vals) and not vals.astype(str).str.fullmatch(r"\d{5}").all():
                bad = "non-5-digit strings"
        if bad:
            r.add(Alert(r.problem_type, D, f"{col} expected {typ}, got {bad}", column=col, observed=bad, expected=typ))
    return r


def check_date_format(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("c_date_format_switch")
    for col in DATE_COLUMNS:
        s = _col(df, col)
        if s is None:
            continue
        bad = s.notna() & ~s.astype(str).str.match(ISO_DATE_RE)
        rows = df.index[bad].tolist()
        if rows:
            r.add(Alert(r.problem_type, D, f"{len(rows)} {col} values not ISO-8601 (first at row {rows[0]})",
                        rows=rows, column=col, observed=str(s.iloc[rows[0]]), expected="YYYY-MM-DDTHH:MM:SS.fff"))
    return r


def check_lat_lon(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("d_lat_lon_swapped")
    lat, lon = _col(df, "latitude"), _col(df, "longitude")
    if lat is None or lon is None:
        return r
    lat, lon = pd.to_numeric(lat, errors="coerce"), pd.to_numeric(lon, errors="coerce")
    out = lat.notna() & ((lat < NYC_LAT[0]) | (lat > NYC_LAT[1]) | (lon < NYC_LON[0]) | (lon > NYC_LON[1]))
    rows = df.index[out].tolist()
    if rows:
        swapped = sum(NYC_LAT[0] <= lon[i] <= NYC_LAT[1] and NYC_LON[0] <= lat[i] <= NYC_LON[1] for i in rows)
        r.add(Alert(r.problem_type, D, f"{len(rows)} rows outside NYC bounding box ({swapped} fit if lat/lon are swapped)",
                    rows=rows, column="latitude,longitude", observed=f"({lat[rows[0]]}, {lon[rows[0]]})",
                    expected=f"lat in {NYC_LAT}, lon in {NYC_LON}"))
    return r


def check_exact_duplicates(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("e_exact_duplicates")
    dup = df.astype(str).duplicated(keep=False)
    rows = df.index[dup].tolist()
    if rows:
        r.add(Alert(r.problem_type, D, f"{len(rows)} rows are exact copies of another row", rows=rows,
                    column="*", observed=f"unique_key {df.iloc[rows[0]].get('unique_key')}", expected="each row unique"))
    return r


def _norm_addr(s: pd.Series) -> pd.Series:
    out = s.fillna("").str.upper().str.replace(r"[^\w\s]", "", regex=True).str.replace(r"\s+", " ", regex=True).str.strip()
    for pat, rep in ADDR_NORMALISE:
        out = out.str.replace(pat, rep, regex=True)
    return out


def check_near_duplicates(df: pd.DataFrame, _: RuleReference, window_min: float = 10.0) -> DetectionResult:
    r = _res("f_near_duplicates")
    if not {"incident_address", "complaint_type", "descriptor", "created_date", "unique_key"} <= set(df.columns):
        return r
    t = pd.to_datetime(df["created_date"], errors="coerce", format="mixed")
    key = _norm_addr(df["incident_address"]) + "|" + df["complaint_type"].fillna("") + "|" + df["descriptor"].fillna("")
    tmp = pd.DataFrame({"key": key, "t": t, "uk": df["unique_key"]}).loc[key.str.split("|").str[0] != ""]
    tmp = tmp.sort_values(["key", "t"])
    gap = tmp.groupby("key")["t"].diff().dt.total_seconds() / 60
    hit = (gap <= window_min) & (tmp["uk"] != tmp.groupby("key")["uk"].shift())
    rows: set[int] = set()
    for i in tmp.index[hit.fillna(False).values]:
        pos = tmp.index.get_loc(i)
        rows.update({i, tmp.index[pos - 1]})
    if rows:
        rows_l = sorted(rows)
        r.add(Alert(r.problem_type, D, f"{len(rows_l)} rows share normalised address+complaint+descriptor within {window_min:.0f} min",
                    rows=rows_l, column="incident_address,complaint_type,descriptor,created_date",
                    observed=str(df.at[rows_l[0], "incident_address"]), expected="one request per incident"))
    return r


def check_agency_null_spike(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("g_agency_null_spike")
    if "agency" not in df.columns:
        return r
    for col, limit in MAX_AGENCY_NULL_RATE.items():
        if col not in df.columns:
            continue
        g = df[col].isna().groupby(df["agency"]).agg(["mean", "size"])
        for agency, row in g[(g["size"] >= 20) & (g["mean"] > limit)].iterrows():
            rows = df.index[(df["agency"] == agency) & df[col].isna()].tolist()
            r.add(Alert(r.problem_type, D, f"{agency}: {row['mean']:.0%} of {int(row['size'])} rows null in {col}",
                        rows=rows, column=col, observed=f"{row['mean']:.0%}", expected=f"<= {limit:.0%}"))
    return r


def check_closed_before_created(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("h_closed_before_created")
    if not {"created_date", "closed_date"} <= set(df.columns):
        return r
    c = pd.to_datetime(df["created_date"], errors="coerce", format="mixed")
    k = pd.to_datetime(df["closed_date"], errors="coerce", format="mixed")
    rows = df.index[k < c].tolist()
    if rows:
        r.add(Alert(r.problem_type, D, f"{len(rows)} rows closed before they were created", rows=rows,
                    column="closed_date", observed=str(df.at[rows[0], "closed_date"]),
                    expected=f">= created_date {df.at[rows[0], 'created_date']}"))
    return r


def check_zip_borough(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("i_zip_borough_mismatch")
    if not {"incident_zip", "borough"} <= set(df.columns):
        return r
    ok = [zip_borough_ok(z, b) for z, b in zip(df["incident_zip"], df["borough"])]
    rows = [i for i, v in enumerate(ok) if v is False]
    if rows:
        b = str(df.at[rows[0], "borough"]).upper()
        r.add(Alert(r.problem_type, D, f"{len(rows)} ZIPs outside their borough's USPS prefixes", rows=rows,
                    column="incident_zip", observed=f"{df.at[rows[0], 'incident_zip']} in {b}",
                    expected=f"prefix in {BOROUGH_ZIP_PREFIXES.get(b)}"))
    return r


def check_complaint_descriptor(df: pd.DataFrame, ref: RuleReference) -> DetectionResult:
    r = _res("j_complaint_descriptor_mismatch")
    if not {"complaint_type", "descriptor"} <= set(df.columns):
        return r
    rows = [i for i, (c, d) in enumerate(zip(df["complaint_type"], df["descriptor"]))
            if isinstance(d, str) and (c, d) not in ref.allowed_pairs]
    if rows:
        i = rows[0]
        r.add(Alert(r.problem_type, D, f"{len(rows)} (complaint_type, descriptor) pairs not in the reviewed allowlist",
                    rows=rows, column="descriptor", observed=f"{df.at[i, 'complaint_type']} / {df.at[i, 'descriptor']}",
                    expected="pair present in allowlist"))
    return r


def check_resolution_status(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("k_resolution_contradicts_status")
    if not {"status", "resolution_description"} <= set(df.columns):
        return r
    text = df["resolution_description"].fillna("")
    st = df["status"].fillna("")
    open_done = (st != "Closed") & text.str.contains(CLOSING_RE)
    closed_pending = (st == "Closed") & text.str.contains(PENDING_RE) & ~text.str.contains(CLOSING_RE)
    for mask, why in ((open_done, "status not Closed but text says work is done"),
                      (closed_pending, "status Closed but text says work is still pending")):
        rows = df.index[mask].tolist()
        if rows:
            r.add(Alert(r.problem_type, D, f"{len(rows)} rows: {why}", rows=rows, column="status,resolution_description",
                        observed=f"{st[rows[0]]}: {text[rows[0]][:80]}", expected="status consistent with resolution"))
    return r


def check_pii(df: pd.DataFrame, _: RuleReference) -> DetectionResult:
    r = _res("l_pii_in_free_text")
    for col in ("descriptor", "resolution_description"):
        if col not in df.columns:
            continue
        text = df[col].fillna("").astype(str).map(lambda s: PII_ALLOWLIST_RE.sub("", s))
        for name, rx in (("phone", PHONE_RE), ("email", EMAIL_RE), ("name", NAME_RE)):
            hit = text.str.contains(rx, regex=True)
            rows = df.index[hit].tolist()
            if rows:
                m = rx.search(text[rows[0]])
                r.add(Alert(r.problem_type, D, f"{len(rows)} {col} values contain a {name}", rows=rows, column=col,
                            observed=m.group(0) if m else None, expected=f"no {name} in free text"))
    return r


RULES = {
    "a_column_renamed_or_dropped": check_columns,
    "b_column_type_change": check_types,
    "c_date_format_switch": check_date_format,
    "d_lat_lon_swapped": check_lat_lon,
    "e_exact_duplicates": check_exact_duplicates,
    "f_near_duplicates": check_near_duplicates,
    "g_agency_null_spike": check_agency_null_spike,
    "h_closed_before_created": check_closed_before_created,
    "i_zip_borough_mismatch": check_zip_borough,
    "j_complaint_descriptor_mismatch": check_complaint_descriptor,
    "k_resolution_contradicts_status": check_resolution_status,
    "l_pii_in_free_text": check_pii,
}
assert set(RULES) == set(PROBLEM_TYPES)


def run_rules(df: pd.DataFrame, ref: RuleReference, types: list[str] | None = None) -> dict[str, DetectionResult]:
    return {pt: RULES[pt](df, ref) for pt in (types or list(RULES))}


__all__ = ["RuleReference", "RULES", "run_rules"]
