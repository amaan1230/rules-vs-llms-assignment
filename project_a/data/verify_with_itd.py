"""Verify every structured test case against the official ITD calculator.

The expected values in test_cases.json were first produced by the rules engine, which
would make the suite circular. This script removes the circularity: it executes the
Income Tax Department's own calculator code (project_a/itd_reference/itdcalc.js) on
every case and checks the stored expected tax against it. A case is marked
`verified_with_itd: true` only if both regimes match to the rupee.

Run:  python -m project_a.data.verify_with_itd
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from project_a.data.test_cases import load_test_cases
from project_a.itd_reference.itd_oracle import NodeUnavailableError, run_itd_calculator

logger = logging.getLogger(__name__)
_DIR = Path(__file__).resolve().parent
_SNAPSHOT = _DIR / "official_itd_verified.json"
_CASES = _DIR / "test_cases.json"


def verify_all(write: bool = True) -> dict[str, Any]:
    """Run all cases through the ITD calculator; optionally persist the snapshot."""
    cases = load_test_cases()
    try:
        itd = run_itd_calculator([c.input for c in cases])
    except NodeUnavailableError as exc:
        logger.warning("%s Using the committed snapshot instead.", exc)
        return json.loads(_SNAPSHOT.read_text(encoding="utf-8"))

    rows: list[dict[str, Any]] = []
    for tc, r in zip(cases, itd):
        match = (
            r.old_total_tax == tc.expected.old_total_tax
            and r.new_total_tax == tc.expected.new_total_tax
        )
        rows.append({
            "case_id": tc.case_id,
            "financial_year": tc.input.financial_year,
            "gross_salary": tc.input.gross_salary,
            "itd_old_tax": r.old_total_tax,
            "expected_old_tax": tc.expected.old_total_tax,
            "itd_new_tax": r.new_total_tax,
            "expected_new_tax": tc.expected.new_total_tax,
            "exact_match": match,
        })

    snapshot = {
        "source": "Income Tax Department e-Filing calculator code (itdcalc.js, static.incometax.gov.in), run headlessly in Node",
        "total_verified": len(rows),
        "exact_matches": sum(r["exact_match"] for r in rows),
        "mismatches": [r for r in rows if not r["exact_match"]],
        "cases": rows,
    }
    if write:
        _SNAPSHOT.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        verified = {r["case_id"] for r in rows if r["exact_match"]}
        raw = json.loads(_CASES.read_text(encoding="utf-8"))
        for item in raw:
            item["verified_with_itd"] = item["case_id"] in verified
        _CASES.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    return snapshot


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    snap = verify_all()
    print(f"ITD-verified: {snap['exact_matches']}/{snap['total_verified']} exact matches")
