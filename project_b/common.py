"""Shared Project B definitions: data contract, problem types, alerts, batch loading.

Everything a detector needs to agree on lives here, so the injector, the three detector
families and the hybrid pipeline all speak the same language.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_CSV = REPO_ROOT / "project_b" / "data" / "nyc311_2023_raw.csv.gz"
RESULTS_DIR = REPO_ROOT / "results"

# ---------------------------------------------------------------------------
# Problem types (Task 2 a-l). `level` says how detection is scored.
# ---------------------------------------------------------------------------
PROBLEM_TYPES: dict[str, dict[str, str]] = {
    "a_column_renamed_or_dropped": {"level": "batch", "label": "Renamed or dropped column"},
    "b_column_type_change": {"level": "batch", "label": "Column type change"},
    "c_date_format_switch": {"level": "row", "label": "Date format switch mid-batch"},
    "d_lat_lon_swapped": {"level": "row", "label": "Latitude/longitude swapped"},
    "e_exact_duplicates": {"level": "row", "label": "Exact duplicates"},
    "f_near_duplicates": {"level": "row", "label": "Near-duplicates"},
    "g_agency_null_spike": {"level": "batch", "label": "Null spike in one agency"},
    "h_closed_before_created": {"level": "row", "label": "Closed date before created date"},
    "i_zip_borough_mismatch": {"level": "row", "label": "ZIP inconsistent with borough"},
    "j_complaint_descriptor_mismatch": {"level": "row", "label": "Complaint Type vs Descriptor"},
    "k_resolution_contradicts_status": {"level": "row", "label": "Resolution contradicts Status"},
    "l_pii_in_free_text": {"level": "row", "label": "PII in free text"},
}

# ---------------------------------------------------------------------------
# Data contract (what a "good" batch looks like). Declarative: edit here, not in code.
# ---------------------------------------------------------------------------
CONTRACT_COLUMNS: dict[str, str] = {
    "unique_key": "string",
    "created_date": "datetime_iso",
    "closed_date": "datetime_iso",
    "agency": "string",
    "agency_name": "string",
    "complaint_type": "string",
    "descriptor": "string",
    "location_type": "string",
    "incident_zip": "zip5",
    "incident_address": "string",
    "city": "string",
    "borough": "string",
    "status": "string",
    "resolution_description": "string",
    "resolution_action_updated_date": "datetime_iso",
    "latitude": "float",
    "longitude": "float",
}
DATE_COLUMNS = ["created_date", "closed_date", "resolution_action_updated_date"]
TEXT_COLUMNS = ["descriptor", "resolution_description"]
# Maximum null rate any single agency may show for a column in a batch (declared, not learned).
MAX_AGENCY_NULL_RATE: dict[str, float] = {
    "descriptor": 0.30,
    "resolution_description": 0.30,
    "incident_zip": 0.30,
    "closed_date": 0.40,
    "latitude": 0.30,
    "longitude": 0.30,
    "incident_address": 0.40,
}
ISO_DATE_RE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{3})?$"
NYC_LAT = (40.49, 40.92)
NYC_LON = (-74.27, -73.68)

# USPS ZIP prefixes by borough (official ranges; Queens spans 110/111/113/114/116).
BOROUGH_ZIP_PREFIXES: dict[str, tuple[str, ...]] = {
    "MANHATTAN": ("100", "101", "102"),
    "STATEN ISLAND": ("103",),
    "BRONX": ("104",),
    "BROOKLYN": ("112",),
    "QUEENS": ("110", "111", "113", "114", "116"),
}

PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]\d{4}(?!\d)")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
NAME_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+[A-Z][a-z]+"
    r"|\b(?:caller|complainant|tenant|resident|my name is|name:)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?",
)


@dataclass
class Alert:
    """One detector finding. The more fields filled in, the better it explains itself."""

    problem_type: str
    detector: str  # rules | stats | llm
    message: str
    rows: list[int] = field(default_factory=list)  # batch row positions; empty = batch-level
    column: str | None = None
    observed: str | None = None
    expected: str | None = None

    def explainability_score(self) -> int:
        """0-4: does the alert say WHERE (rows/col), WHAT it saw, and WHAT was expected?"""
        return sum([
            bool(self.rows) or PROBLEM_TYPES[self.problem_type]["level"] == "batch",
            self.column is not None,
            self.observed is not None,
            self.expected is not None,
        ])


@dataclass
class DetectionResult:
    problem_type: str
    detector: str
    flagged_rows: set[int] = field(default_factory=set)
    batch_flag: bool = False
    alerts: list[Alert] = field(default_factory=list)

    def add(self, alert: Alert) -> None:
        self.alerts.append(alert)
        self.flagged_rows.update(alert.rows)
        self.batch_flag = True


def load_raw() -> pd.DataFrame:
    """Load the raw 2023 sample exactly as NYC Open Data serves it (all strings)."""
    if not RAW_CSV.exists():
        from project_b.data.fetch_nyc311 import fetch_nyc311_2023

        fetch_nyc311_2023()
    df = pd.read_csv(RAW_CSV, dtype=str, keep_default_na=False, na_values=[""])
    return df


def to_typed(df: pd.DataFrame) -> pd.DataFrame:
    """Apply the contract's physical types: floats for coordinates, strings elsewhere."""
    out = df.copy()
    for col in ("latitude", "longitude"):
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").astype("float64")
    return out.reset_index(drop=True)


def zip_borough_ok(zip_val: object, borough: object) -> bool | None:
    """True/False if checkable, None if borough/zip missing or 'Unspecified'."""
    if zip_val is None or borough is None or (isinstance(zip_val, float) and np.isnan(zip_val)):
        return None
    b = str(borough).strip().upper()
    z = str(zip_val).strip()
    if b not in BOROUGH_ZIP_PREFIXES or not z:
        return None
    return bool(re.fullmatch(r"\d{5}", z)) and z[:3] in BOROUGH_ZIP_PREFIXES[b]


def batches(df: pd.DataFrame, size: int) -> list[pd.DataFrame]:
    return [df.iloc[i:i + size].reset_index(drop=True) for i in range(0, len(df) - size + 1, size)]
