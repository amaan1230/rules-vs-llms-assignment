"""Detector family (c): Gemini review of a batch sample.

One call reviews the batch schema (column names + dtypes) and up to `max_rows` rows,
and must return every one of the 12 problem types it sees, with row ids and reasons.
Row text is truncated to keep the token bill predictable.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pandas as pd

from common.gemini_client import GeminiClient, LLMCallMetrics
from project_b.common import PROBLEM_TYPES, Alert, DetectionResult

logger = logging.getLogger(__name__)
D = "llm"
_CODES = {k.split("_", 1)[0]: k for k in PROBLEM_TYPES}  # 'a' -> 'a_column_renamed_or_dropped'

SYSTEM_PROMPT = """You are a data-quality reviewer for NYC 311 service-request data that feeds executive dashboards.
Expected schema (name: type): unique_key: str, created_date / closed_date / resolution_action_updated_date: ISO-8601 str
'YYYY-MM-DDTHH:MM:SS.000', agency, agency_name, complaint_type, descriptor, location_type: str, incident_zip: 5-digit str,
incident_address, city, borough, status, resolution_description: str, latitude / longitude: float (NYC is ~40.5-40.9 N, -74.3 to -73.7 W).

Report ONLY these problem types, by code:
a = a column renamed or dropped (compare to expected schema)
b = a column's type changed (e.g. numbers arriving as strings, ZIP as float)
c = date format switches partway through the batch
d = latitude and longitude swapped
e = exact duplicate rows
f = near-duplicates (same request re-submitted with slightly altered timestamp or text)
g = one agency's records show a spike of nulls in a column
h = closed_date earlier than created_date
i = ZIP code inconsistent with borough
j = complaint_type inconsistent with descriptor
k = resolution_description contradicts status
l = personal data (phone numbers, emails, person names) in free text. Agency hotline numbers and nyc.gov emails are NOT personal data.

Return JSON only:
{"batch_issues": [{"code": "a", "column": "...", "explanation": "..."}],
 "row_issues": [{"row": <row id>, "code": "h", "column": "...", "explanation": "..."}]}
List a row once per code. If nothing is wrong return empty lists. Do not guess: only report what the data shows."""


def _compact(df: pd.DataFrame, rows: list[int], text_limit: int = 160) -> str:
    lines = []
    for i in rows:
        rec: dict[str, Any] = {"row": int(i)}
        for c in df.columns:
            v = df.at[i, c]
            if v is None or (isinstance(v, float) and pd.isna(v)):
                rec[c] = None
            elif isinstance(v, str):
                rec[c] = v[:text_limit]
            else:
                rec[c] = v.item() if hasattr(v, "item") else v
        lines.append(json.dumps(rec, default=str, ensure_ascii=False))
    return "\n".join(lines)


def build_prompt(df: pd.DataFrame, rows: list[int]) -> str:
    schema = ", ".join(f"{c}: {df[c].dtype}" for c in df.columns)
    return (
        f"BATCH SCHEMA ({len(df)} rows in batch): {schema}\n"
        f"Agency row counts in batch: {df['agency'].value_counts().to_dict() if 'agency' in df.columns else 'n/a'}\n"
        f"Null counts per column in batch: {df.isna().sum().to_dict()}\n\n"
        f"SAMPLE ROWS (JSON lines, {len(rows)} of {len(df)}):\n{_compact(df, rows)}"
    )


def llm_review(df: pd.DataFrame, rows: list[int], client: GeminiClient) -> tuple[dict[str, DetectionResult], LLMCallMetrics]:
    """Review the given rows of `df`; returns a DetectionResult per problem type."""
    raw, metrics = client.generate_json(build_prompt(df, rows), system_instruction=SYSTEM_PROMPT)
    results = {pt: DetectionResult(pt, D) for pt in PROBLEM_TYPES}
    allowed = set(rows)
    for item in raw.get("batch_issues", []) or []:
        pt = _CODES.get(str(item.get("code", "")).strip().lower()[:1])
        if pt:
            results[pt].add(Alert(pt, D, str(item.get("explanation", ""))[:300], column=item.get("column")))
    for item in raw.get("row_issues", []) or []:
        pt = _CODES.get(str(item.get("code", "")).strip().lower()[:1])
        try:
            row = int(item.get("row"))
        except (TypeError, ValueError):
            continue
        if pt and row in allowed:  # ignore hallucinated row ids
            results[pt].add(Alert(pt, D, str(item.get("explanation", ""))[:300], rows=[row], column=item.get("column")))
    return results, metrics


CONFIRM_PROMPT = """You adjudicate data-quality suspicions on NYC 311 service requests flagged by cheaper checks.
For each item decide whether the suspected problem is REAL. Codes:
j = complaint_type inconsistent with descriptor (a rare but plausible pairing is NOT a problem)
k = resolution_description contradicts status (e.g. status Open but text says the work was completed, or
    status Closed but text says the work has not been done yet). HPD's "the original complaint is still open"
    on a Closed duplicate is NOT a contradiction.
l = personal data of a private person (phone, email, person's name) in free text. Agency hotlines,
    nyc.gov emails, street names, business names and place names are NOT personal data.
Return JSON only: {"verdicts": [{"id": <item id>, "real": true|false, "reason": "..."}]}"""


def llm_confirm(items: list[dict[str, Any]], client: GeminiClient) -> tuple[dict[int, tuple[bool, str]], LLMCallMetrics]:
    """items: [{"id": int, "code": "j|k|l", "row": {...relevant fields...}}] -> {id: (real, reason)}"""
    payload = "\n".join(json.dumps(it, ensure_ascii=False, default=str) for it in items)
    raw, metrics = client.generate_json(f"ITEMS (JSON lines):\n{payload}", system_instruction=CONFIRM_PROMPT)
    out: dict[int, tuple[bool, str]] = {}
    for v in raw.get("verdicts", []) or []:
        try:
            out[int(v["id"])] = (bool(v.get("real")), str(v.get("reason", ""))[:200])
        except (KeyError, TypeError, ValueError):
            continue
    return out, metrics
