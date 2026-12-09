"""Loader for the 250 structured Project A test cases and their ITD-calculator verification snapshot."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from project_a.rules_engine.models import FinancialYear, TaxInput

_DATA_DIR = Path(__file__).resolve().parent


class ExpectedTaxOutcome(BaseModel):
    old_taxable_income: int
    old_total_tax: int
    new_taxable_income: int
    new_total_tax: int
    recommended_regime: Literal["old", "new", "equal"]
    savings: int


class TaxTestCase(BaseModel):
    case_id: str
    category: str
    description: str
    input: TaxInput
    expected: ExpectedTaxOutcome
    verified_with_itd: bool = False


def load_test_cases(financial_year: FinancialYear | None = None) -> list[TaxTestCase]:
    """Load structured test cases from test_cases.json, optionally filtered by FY."""
    raw = json.loads((_DATA_DIR / "test_cases.json").read_text(encoding="utf-8"))
    cases = [TaxTestCase.model_validate(item) for item in raw]
    if financial_year is not None:
        cases = [c for c in cases if c.input.financial_year == financial_year]
    return cases


def load_official_itd_snapshot() -> dict:
    """Load the snapshot of cases verified against the official Income Tax Department calculator."""
    return json.loads((_DATA_DIR / "official_itd_verified.json").read_text(encoding="utf-8"))
