"""Independent oracle: the Income Tax Department's official calculator code.

`itdcalc.js` is the JavaScript that powers the e-Filing portal's tax calculator
(fetched from static.incometax.gov.in). We execute it headlessly in Node so that
every structured test case can be checked against the official calculator, not
just a hand-picked subset.

The ITD calculator takes *net salary* (after Sec 10 exemptions and the standard
deduction) plus Chapter VI-A amounts, so HRA (Rule 2A), the standard deduction and
the 80D sub-caps are computed by `salary_inputs_for_itd` below and are covered by
hand-worked unit tests instead (see tests/test_project_a.py).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from project_a.rules_engine.models import TaxInput

_DIR = Path(__file__).resolve().parent


class NodeUnavailableError(RuntimeError):
    """Raised when Node.js is not installed, so the official calculator cannot run."""


@dataclass(frozen=True)
class ITDResult:
    old_total_tax: int
    new_total_tax: int
    old_detail: dict
    new_detail: dict


def _r(x: Decimal) -> int:
    return int(x.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def salary_inputs_for_itd(inp: TaxInput) -> dict:
    """Pre-compute the salary-head figures the ITD calculator expects as inputs.

    Written independently of the rules engine (from Sec 10(13A)/Rule 2A, Sec 16(ia),
    Sec 80C/80CCD(1B)/80D text) so it does not inherit the engine's bugs.
    """
    hra = 0
    base = inp.basic_salary + inp.da_retirement
    if inp.hra_received > 0 and inp.rent_paid > 0 and base > 0:
        pct = Decimal("0.50") if inp.is_metro else Decimal("0.40")
        hra = min(
            inp.hra_received,
            max(0, inp.rent_paid - _r(Decimal("0.10") * base)),
            _r(pct * base),
        )
    old_after_hra = max(0, inp.gross_salary - hra)
    old_slinc = max(0, old_after_hra - min(50_000, old_after_hra))
    new_slinc = max(0, inp.gross_salary - min(75_000, inp.gross_salary))
    self_cap = 50_000 if (inp.is_resident and inp.age >= 60) else 25_000
    par_cap = 50_000 if inp.parents_senior_citizen else 25_000
    ded80d = min(inp.health_insurance_self, self_cap) + min(inp.health_insurance_parents, par_cap)
    # Sec 24(b) cap and Sec 71(3A) set-off cap are both Rs. 2 lakh; loss cannot exceed salary.
    hp_loss = min(inp.home_loan_interest, 200_000, old_slinc)
    return {
        "assYr": "2025-26" if inp.financial_year == "FY 2024-25" else "2026-27",
        "is_resident": inp.is_resident,
        "age": inp.age,
        "old_slinc": old_slinc,
        "new_slinc": new_slinc,
        "home_loan_interest": hp_loss,
        "ded80c": min(inp.section_80c, 150_000),
        "ded80ccd1b": min(inp.section_80ccd_1b, 50_000),
        "ded80d": ded80d,
    }


def run_itd_calculator(inputs: list[TaxInput]) -> list[ITDResult]:
    """Run the official ITD calculator on a batch of inputs (one Node process)."""
    node = shutil.which("node")
    if node is None:
        raise NodeUnavailableError("Node.js is required to execute the official ITD calculator.")
    payloads = [{"id": i, **salary_inputs_for_itd(x)} for i, x in enumerate(inputs)]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(payloads, fh)
        tmp = fh.name
    try:
        out = subprocess.check_output([node, str(_DIR / "run_itd.js"), tmp], text=True)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return [
        ITDResult(
            old_total_tax=int(r["old"]["total_tax"]),
            new_total_tax=int(r["new"]["total_tax"]),
            old_detail=r["old"],
            new_detail=r["new"],
        )
        for r in json.loads(out)
    ]

