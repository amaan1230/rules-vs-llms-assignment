"""Unit & integration tests for Project A (Rules Engine, Compiled Rules, Parser, ITD Parity)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from project_a.data.plain_language_cases import PLAIN_LANGUAGE_CASES
from project_a.data.test_cases import load_official_itd_snapshot, load_test_cases
from project_a.hybrid_engine.compiled_rules_engine import CompiledRulesEngine
from project_a.parser.nl_parser import DeterministicNLParser
from project_a.rules_engine.calculator import TaxRulesEngine
from project_a.rules_engine.models import TaxInput


def test_at_least_200_test_cases() -> None:
    cases = load_test_cases()
    assert len(cases) >= 200


def test_at_least_30_official_itd_verified() -> None:
    snap = load_official_itd_snapshot()
    assert snap["total_verified"] >= 30
    assert snap["exact_matches"] == snap["total_verified"]


def test_rules_engine_rupee_exact_all_250_cases() -> None:
    engine = TaxRulesEngine()
    cases = load_test_cases()
    for tc in cases:
        res = engine.compare(tc.input)
        assert res.old_regime.taxable_income == tc.expected.old_taxable_income, tc.case_id
        assert res.old_regime.total_tax == tc.expected.old_total_tax, tc.case_id
        assert res.new_regime.taxable_income == tc.expected.new_taxable_income, tc.case_id
        assert res.new_regime.total_tax == tc.expected.new_total_tax, tc.case_id
        assert res.recommended_regime == tc.expected.recommended_regime, tc.case_id
        assert res.savings == tc.expected.savings, tc.case_id


def test_compiled_rules_engine_rupee_exact_all_250_cases() -> None:
    compiled = CompiledRulesEngine()
    cases = load_test_cases()
    for tc in cases:
        res = compiled.compare(tc.input)
        assert res["old_regime"]["total_tax"] == tc.expected.old_total_tax, tc.case_id
        assert res["new_regime"]["total_tax"] == tc.expected.new_total_tax, tc.case_id
        assert res["recommended_regime"] == tc.expected.recommended_regime, tc.case_id


def test_clause_traceability_non_empty() -> None:
    engine = TaxRulesEngine()
    sample = TaxInput(
        financial_year="FY 2024-25",
        gross_salary=1_800_000,
        basic_salary=900_000,
        hra_received=360_000,
        rent_paid=300_000,
        is_metro=True,
        section_80c=150_000,
        section_80ccd_1b=50_000,
        health_insurance_self=25_000,
        health_insurance_parents=50_000,
        parents_senior_citizen=True,
        home_loan_interest=200_000,
    )
    res = engine.compare(sample)
    for reg in (res.old_regime, res.new_regime):
        assert len(reg.clauses) >= 3
        assert all(c.clause_id and c.formula for c in reg.clauses)


def test_rules_engine_determinism_10x() -> None:
    engine = TaxRulesEngine()
    sample = TaxInput(financial_year="FY 2024-25", gross_salary=780_000)
    outputs = [engine.compare(sample).model_dump() for _ in range(10)]
    assert all(o == outputs[0] for o in outputs)


def test_plain_language_50_cases_present() -> None:
    assert len(PLAIN_LANGUAGE_CASES) == 50


@pytest.mark.parametrize("case", PLAIN_LANGUAGE_CASES, ids=[c.case_id for c in PLAIN_LANGUAGE_CASES])
def test_deterministic_parser_on_50_plain_cases(case) -> None:
    parser = DeterministicNLParser()
    parsed = parser.parse(case.text)
    assert parsed.status == case.expected_status, f"{case.case_id}: {parsed}"
    if case.expected_status == "complete" and case.expected_input is not None:
        assert parsed.tax_input == case.expected_input, f"{case.case_id}: {parsed.tax_input} != {case.expected_input}"
    if case.expected_status == "needs_clarification":
        assert len(parsed.clarifying_questions) >= 1, f"{case.case_id} missing clarifying question"


# --- Hand-worked statutory examples (independent of any engine output) ---

def test_hra_rule_2a_hand_worked() -> None:
    # Non-metro: min(HRA 2,40,000; rent 2,40,000 - 10% of 6,00,000 = 1,80,000; 40% of 6,00,000 = 2,40,000)
    # = 1,80,000. Old TI = 12,00,000 - 1,80,000 - 50,000 - 1,50,000 = 8,20,000.
    # Tax = 12,500 + 20% x 3,20,000 = 76,500; cess 3,060; total 79,560.
    res = TaxRulesEngine().compare(TaxInput(
        financial_year="FY 2024-25", gross_salary=1_200_000, basic_salary=600_000, hra_received=240_000,
        rent_paid=240_000, section_80c=150_000,
    ))
    assert res.old_regime.hra_exemption == 180_000
    assert res.old_regime.taxable_income == 820_000
    assert res.old_regime.total_tax == 79_560


def test_80d_caps_hand_worked() -> None:
    # Self (age 40) capped at 25,000; senior-citizen parents capped at 50,000 -> 75,000.
    res = TaxRulesEngine().compare(TaxInput(
        financial_year="FY 2024-25", gross_salary=900_000, age=40, health_insurance_self=40_000,
        health_insurance_parents=60_000, parents_senior_citizen=True,
    ))
    assert res.old_regime.chapter_via_deductions == 75_000


def test_surcharge_is_truncated_not_rounded() -> None:
    # New regime FY24-25, TI 60,00,050: slab tax 14,90,015; 10% surcharge = 1,49,001.5.
    # ITD calculator truncates -> 1,49,001 (the original engine rounded to 1,49,002).
    res = TaxRulesEngine().compare(TaxInput(financial_year="FY 2024-25", gross_salary=6_075_050))
    assert res.new_regime.slab_tax == 1_490_015
    assert res.new_regime.surcharge == 149_001
    assert res.new_regime.total_tax == 1_704_576
    assert CompiledRulesEngine().compare(TaxInput(financial_year="FY 2024-25", gross_salary=6_075_050))["new_regime"]["total_tax"] == 1_704_576


# --- Differential fuzzing: hand-coded vs compiled vs official ITD calculator ---

def _random_inputs(n: int, seed: int) -> list[TaxInput]:
    import random

    rng = random.Random(seed)
    out: list[TaxInput] = []
    for _ in range(n):
        mode = rng.random()
        if mode < 0.4:
            g = rng.randint(0, 3_000_000)
        elif mode < 0.7:
            g = rng.choice([5_000_000, 10_000_000, 20_000_000, 50_000_000]) + rng.randint(-100_000, 1_500_000)
        else:
            g = rng.randint(3_000_000, 700_000_000)
        b = rng.randint(0, g // 2)
        out.append(TaxInput(
            financial_year=rng.choice(["FY 2024-25", "FY 2025-26"]),
            gross_salary=g, basic_salary=b,
            hra_received=rng.randint(0, max(0, min(g - b, b // 2))),
            rent_paid=rng.randint(0, b), is_metro=rng.random() < 0.5,
            age=rng.choice([30, 45, 62, 75, 81, 90]), is_resident=rng.random() < 0.85,
            section_80c=rng.randint(0, 250_000), section_80ccd_1b=rng.randint(0, 80_000),
            health_insurance_self=rng.randint(0, 60_000), health_insurance_parents=rng.randint(0, 60_000),
            parents_senior_citizen=rng.random() < 0.5, home_loan_interest=rng.randint(0, 300_000),
        ))
    return out


def test_compiled_matches_hand_coded_on_random_inputs() -> None:
    engine, compiled = TaxRulesEngine(), CompiledRulesEngine()
    for x in _random_inputs(3000, seed=11):
        a, c = engine.compare(x), compiled.compare(x)
        assert (a.old_regime.total_tax, a.new_regime.total_tax) == (
            c["old_regime"]["total_tax"], c["new_regime"]["total_tax"]
        ), x


def test_hand_coded_matches_official_itd_calculator_on_random_inputs() -> None:
    import shutil

    if shutil.which("node") is None:
        pytest.skip("Node.js not installed; cannot execute the official ITD calculator")
    from project_a.itd_reference.itd_oracle import run_itd_calculator

    inputs = _random_inputs(3000, seed=23)
    engine = TaxRulesEngine()
    for x, r in zip(inputs, run_itd_calculator(inputs)):
        res = engine.compare(x)
        assert (res.old_regime.total_tax, res.new_regime.total_tax) == (r.old_total_tax, r.new_total_tax), x


def test_financial_year_is_required() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        TaxInput(gross_salary=1_000_000)  # type: ignore[call-arg]


def test_compiled_module_rejects_unknown_financial_year() -> None:
    with pytest.raises(ValueError):
        CompiledRulesEngine()._mod.calculate_tax_from_dict({"financial_year": "FY 2026-27", "gross_salary": 1_000_000})
