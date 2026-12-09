"""Task 2: inject each of the 12 problem types into a clean batch at a controlled rate.

`inject(batch, problem_type, rate, rng, reference)` returns (corrupted_batch, truth) where
truth.rows are the batch row positions that carry the problem (row-level types) and
truth.batch_level marks schema/batch problems. Everything is driven by a seeded
numpy Generator, so the same seed gives the same corruption.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from project_b.common import BOROUGH_ZIP_PREFIXES, PROBLEM_TYPES


@dataclass
class GroundTruth:
    problem_type: str
    batch_level: bool
    rows: set[int] = field(default_factory=set)
    detail: str = ""


@dataclass
class InjectionReference:
    """Facts taken from the reference split that make corruptions realistic."""

    zips_by_borough: dict[str, list[str]]
    descriptors_by_complaint: dict[str, set[str]]
    all_descriptors: list[str]
    pending_resolutions: list[str]

    @classmethod
    def from_frame(cls, ref: pd.DataFrame) -> "InjectionReference":
        zips: dict[str, list[str]] = {}
        for b, prefixes in BOROUGH_ZIP_PREFIXES.items():
            z = ref.loc[ref["borough"].str.upper() == b, "incident_zip"].dropna()
            zips[b] = sorted({x for x in z if x[:3] in prefixes})
        d_by_c = ref.dropna(subset=["descriptor"]).groupby("complaint_type")["descriptor"].apply(set).to_dict()
        pending = ref.loc[ref["status"] != "Closed", "resolution_description"].dropna().unique().tolist()
        pending += [
            "The complaint has been received and is pending inspection.",
            "An inspector will be assigned to investigate this condition.",
        ]
        return cls(zips, d_by_c, sorted(ref["descriptor"].dropna().unique()), sorted(set(pending)))


FIRST = ["Maria", "John", "Wei", "Aisha", "Carlos", "Priya", "David", "Fatima", "Kevin", "Sofia"]
LAST = ["Gonzalez", "Smith", "Chen", "Rahman", "Rivera", "Patel", "Cohen", "Okafor", "Murphy", "Rossi"]
ADDR_ABBREV = {" STREET": " ST", " AVENUE": " AVE", " ROAD": " RD", " PLACE": " PL", " BOULEVARD": " BLVD"}


def _pick(rng: np.random.Generator, idx: np.ndarray | list[int], rate: float, minimum: int = 1) -> list[int]:
    idx = np.asarray(idx)
    if len(idx) == 0:
        return []
    k = max(minimum, int(round(rate * len(idx))))
    return sorted(rng.choice(idx, size=min(k, len(idx)), replace=False).tolist())


def _to_us_format(iso: str) -> str:
    """'2023-03-01T23:59:52.000' -> '03/01/2023 11:59:52 PM' (NYC Open Data CSV export style)."""
    return pd.Timestamp(iso).strftime("%m/%d/%Y %I:%M:%S %p")


def inject(
    batch: pd.DataFrame,
    problem_type: str,
    rate: float,
    rng: np.random.Generator,
    ref: InjectionReference,
) -> tuple[pd.DataFrame, GroundTruth]:
    """Return a corrupted copy of `batch` and the ground truth for `problem_type`."""
    if problem_type not in PROBLEM_TYPES:
        raise ValueError(f"unknown problem type {problem_type}")
    df = batch.copy().reset_index(drop=True)
    n = len(df)
    level_batch = PROBLEM_TYPES[problem_type]["level"] == "batch"
    truth = GroundTruth(problem_type, level_batch)

    if problem_type == "a_column_renamed_or_dropped":
        col = str(rng.choice(["complaint_type", "incident_zip", "closed_date", "borough", "descriptor", "latitude"]))
        if rng.random() < 0.5:
            df = df.drop(columns=[col])
            truth.detail = f"dropped {col}"
        else:
            new = str(rng.choice([col.replace("_", " ").title(), col + "_v2", col.upper()]))
            df = df.rename(columns={col: new})
            truth.detail = f"renamed {col} -> {new}"

    elif problem_type == "b_column_type_change":
        col = str(rng.choice(["latitude", "longitude", "incident_zip"]))
        if col == "incident_zip":
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")  # '11214' -> 11214.0
        else:
            df[col] = df[col].map(lambda v: "" if pd.isna(v) else f"{v:.6f}").astype(object)
        truth.detail = f"{col} type changed to {df[col].dtype}"

    elif problem_type == "c_date_format_switch":
        start = int(n * (1 - rate))  # format switches for the last `rate` share of the batch
        rows = list(range(start, n))
        for col in ("created_date", "closed_date"):
            df.loc[rows, col] = df.loc[rows, col].map(lambda v: v if pd.isna(v) else _to_us_format(v))
        truth.rows = set(rows)
        truth.detail = f"rows {start}..{n - 1} switched to MM/DD/YYYY hh:mm:ss AM"

    elif problem_type == "d_lat_lon_swapped":
        cand = df.index[df["latitude"].notna() & df["longitude"].notna()]
        rows = _pick(rng, cand, rate)
        df.loc[rows, ["latitude", "longitude"]] = df.loc[rows, ["longitude", "latitude"]].values
        truth.rows = set(rows)

    elif problem_type == "e_exact_duplicates":
        src = _pick(rng, df.index, rate)
        dup = df.loc[src].copy()
        df = pd.concat([df, dup], ignore_index=True)
        truth.rows = set(src) | set(range(n, n + len(src)))
        truth.detail = "both the original and the copy are labelled"

    elif problem_type == "f_near_duplicates":
        src = _pick(rng, df.index[df["incident_address"].notna()], rate)
        dup = df.loc[src].copy()
        for i in dup.index:
            shift = pd.Timedelta(seconds=int(rng.integers(5, 300)))
            dup.at[i, "created_date"] = (pd.Timestamp(dup.at[i, "created_date"]) + shift).strftime("%Y-%m-%dT%H:%M:%S.000")
            dup.at[i, "unique_key"] = str(90_000_000 + int(rng.integers(0, 9_999_999)))
            addr = str(dup.at[i, "incident_address"])
            changed = False
            for long, short in ADDR_ABBREV.items():
                if long in addr:
                    dup.at[i, "incident_address"] = addr.replace(long, short)
                    changed = True
                    break
            if not changed:
                dup.at[i, "incident_address"] = addr.title()
        df = pd.concat([df, dup], ignore_index=True)
        truth.rows = set(src) | set(range(n, n + len(src)))
        truth.detail = "copy has new unique_key, +5..300 s timestamp and an abbreviated/re-cased address"

    elif problem_type == "g_agency_null_spike":
        counts = df["agency"].value_counts()
        # pick an agency whose column is normally populated, so a spike is a real change
        agency = str(rng.choice(counts[counts >= 30].index.tolist()))
        col = str(rng.choice(["resolution_description", "incident_zip", "latitude"]))
        rows_a = df.index[df["agency"] == agency]
        rows = _pick(rng, rows_a, max(rate, 0.5))
        df.loc[rows, col] = np.nan
        if col == "latitude":
            df.loc[rows, "longitude"] = np.nan
        truth.rows = set(rows)
        truth.detail = f"{len(rows)}/{len(rows_a)} {agency} rows nulled in {col}"

    elif problem_type == "h_closed_before_created":
        cand = df.index[df["closed_date"].notna()]
        rows = _pick(rng, cand, rate)
        for i in rows:
            back = pd.Timedelta(minutes=int(rng.integers(1, 60 * 24 * 30)))
            df.at[i, "closed_date"] = (pd.Timestamp(df.at[i, "created_date"]) - back).strftime("%Y-%m-%dT%H:%M:%S.000")
        truth.rows = set(rows)

    elif problem_type == "i_zip_borough_mismatch":
        cand = df.index[df["borough"].str.upper().isin(BOROUGH_ZIP_PREFIXES) & df["incident_zip"].notna()]
        rows = _pick(rng, cand, rate)
        for i in rows:
            b = df.at[i, "borough"].upper()
            other = str(rng.choice([x for x in BOROUGH_ZIP_PREFIXES if x != b]))
            df.at[i, "incident_zip"] = str(rng.choice(ref.zips_by_borough[other]))
        truth.rows = set(rows)

    elif problem_type == "j_complaint_descriptor_mismatch":
        cand = df.index[df["descriptor"].notna()]
        rows = _pick(rng, cand, rate)
        for i in rows:
            allowed = ref.descriptors_by_complaint.get(df.at[i, "complaint_type"], set())
            pool = [d for d in ref.all_descriptors if d not in allowed]
            df.at[i, "descriptor"] = str(rng.choice(pool))
        truth.rows = set(rows)

    elif problem_type == "k_resolution_contradicts_status":
        closed_rows = df.index[(df["status"] == "Closed") & df["resolution_description"].notna()]
        rows = _pick(rng, closed_rows, rate)
        for j, i in enumerate(rows):
            if j % 2 == 0:  # status says still open, text says the work is done
                df.at[i, "status"] = str(rng.choice(["Open", "In Progress", "Assigned"]))
                df.at[i, "closed_date"] = np.nan
            else:  # status says closed, text says the work has not happened yet
                df.at[i, "resolution_description"] = str(rng.choice(ref.pending_resolutions))
        truth.rows = set(rows)

    elif problem_type == "l_pii_in_free_text":
        cand = df.index[df["resolution_description"].notna()]
        rows = _pick(rng, cand, rate)
        for j, i in enumerate(rows):
            first, last = str(rng.choice(FIRST)), str(rng.choice(LAST))
            kind = j % 4
            if kind == 0:
                pii = f" Caller can be reached at {rng.integers(200, 999)}-{rng.integers(200, 999)}-{rng.integers(1000, 9999)}."
            elif kind == 1:
                pii = f" Contact: {first.lower()}.{last.lower()}{rng.integers(1, 99)}@gmail.com"
            elif kind == 2:
                pii = f" Complainant {first} {last} requested a callback."
            else:  # a bare name with no cue word: the hard case for regexes
                pii = f" {first} {last} says the problem started last week."
            col = "descriptor" if (kind == 3 and pd.notna(df.at[i, "descriptor"]) and rng.random() < 0.5) else "resolution_description"
            df.at[i, col] = str(df.at[i, col]) + pii
        truth.rows = set(rows)

    return df, truth
