"""Task 5: apply the Finance Act 2025 (FY 2025-26) change to all three implementations.

For each implementation this measures, against the 35 FY 2025-26 test cases:
  * size of the change (config fields / lines of rule text),
  * machine time to apply and re-verify it,
  * what happens if the change is NOT applied (stale) or applied PARTIALLY, and whether
    each failure is LOUD (raises) or SILENT (returns a wrong number with no error).

Human editing time cannot be measured by code; it is recorded by hand in
RESULTS_A.md (Task 5 change log).
"""

from __future__ import annotations

import dataclasses
import logging
import time
from typing import Any, Callable

from common.gemini_client import GeminiClient, MissingAPIKeyError, QuotaExhaustedError
from project_a.data.official_rules import FINANCE_ACT_2025_DELTA_FY_2025_26, OFFICIAL_RULES_FY_2024_25
from project_a.data.test_cases import TaxTestCase, load_test_cases
from project_a.hybrid_engine.compiled_rules_engine import CompiledRulesEngine
from project_a.rules_engine.calculator import TAX_CONFIGS, TaxConfig, TaxRulesEngine

logger = logging.getLogger(__name__)

FY25 = "FY 2025-26"


def _score(cases: list[TaxTestCase], fn: Callable[[TaxTestCase], tuple[int, int]]) -> dict[str, Any]:
    """Run fn on every case and classify outcomes as correct / silent-wrong / loud-error."""
    correct = silent = loud = 0
    examples: list[dict[str, Any]] = []
    max_err = 0
    for tc in cases:
        try:
            old_tax, new_tax = fn(tc)
        except Exception as exc:  # noqa: BLE001 - we are classifying failures
            loud += 1
            if len(examples) < 2:
                examples.append({"case_id": tc.case_id, "error": f"{type(exc).__name__}: {exc}"})
            continue
        err = abs(old_tax - tc.expected.old_total_tax) + abs(new_tax - tc.expected.new_total_tax)
        if err == 0:
            correct += 1
        else:
            silent += 1
            max_err = max(max_err, err)
            if len(examples) < 3:
                examples.append({
                    "case_id": tc.case_id,
                    "gross_salary": tc.input.gross_salary,
                    "expected_new_tax": tc.expected.new_total_tax,
                    "got_new_tax": new_tax,
                })
    return {
        "cases": len(cases),
        "correct": correct,
        "silent_wrong": silent,
        "loud_errors": loud,
        "max_rupee_error": max_err,
        "examples": examples,
    }


def _engine_with(fy25_cfg: TaxConfig | None) -> TaxRulesEngine:
    cfgs = {"FY 2024-25": TAX_CONFIGS["FY 2024-25"]}
    if fy25_cfg is not None:
        cfgs[FY25] = fy25_cfg
    return TaxRulesEngine(configs=cfgs)


def hand_coded_experiment(cases: list[TaxTestCase]) -> dict[str, Any]:
    """Hand-coded rules: the change is one new TaxConfig entry."""
    fy24, fy25 = TAX_CONFIGS["FY 2024-25"], TAX_CONFIGS[FY25]
    changed = [
        f.name for f in dataclasses.fields(TaxConfig)
        if f.name != "financial_year" and getattr(fy24, f.name) != getattr(fy25, f.name)
    ]

    def run(engine: TaxRulesEngine) -> Callable[[TaxTestCase], tuple[int, int]]:
        def _f(tc: TaxTestCase) -> tuple[int, int]:
            r = engine.compare(tc.input)
            return r.old_regime.total_tax, r.new_regime.total_tax
        return _f

    full = _engine_with(fy25)
    t0 = time.perf_counter()
    updated = _score(cases, run(full))
    verify_ms = (time.perf_counter() - t0) * 1000

    def default_fy(tc: TaxTestCase) -> tuple[int, int]:
        # Caller sends the previous year's FY (what a default value used to do silently).
        r = full.compare(tc.input.model_copy(update={"financial_year": "FY 2024-25"}))
        return r.old_regime.total_tax, r.new_regime.total_tax

    partial = {
        "slabs_only (87A limit/rebate left at 7L/25k)": dataclasses.replace(
            fy24, financial_year=FY25, new_slabs=fy25.new_slabs),
        "rebate_only (slabs left at FY24-25)": dataclasses.replace(
            fy24, financial_year=FY25, new_87a_limit=fy25.new_87a_limit, new_87a_max_rebate=fy25.new_87a_max_rebate),
        "limit_only (max rebate left at 25k)": dataclasses.replace(
            fy25, new_87a_max_rebate=fy24.new_87a_max_rebate),
    }
    return {
        "change": f"Add one TaxConfig entry; {len(changed)} fields differ from FY 2024-25: {changed}",
        "changed_fields": changed,
        "machine_verify_ms": round(verify_ms, 2),
        "updated": updated,
        "stale_no_config_entry": _score(cases, run(_engine_with(None))),
        "stale_caller_sends_fy24": _score(cases, default_fy),
        "partial_updates": {name: _score(cases, run(_engine_with(cfg))) for name, cfg in partial.items()},
    }


def compiled_experiment(cases: list[TaxTestCase]) -> dict[str, Any]:
    """LLM-compiled rules: the change is a re-compilation + human review of generated code."""
    engine = CompiledRulesEngine()

    def updated(tc: TaxTestCase) -> tuple[int, int]:
        r = engine.compare(tc.input)
        return r["old_regime"]["total_tax"], r["new_regime"]["total_tax"]

    def stale(tc: TaxTestCase) -> tuple[int, int]:
        # A module compiled only from FY 2024-25 text has no FY branch: every FY
        # silently falls through to the FY 2024-25 slabs (the reviewed module's `else:`).
        r = engine._mod.calculate_tax_from_dict({**tc.input.model_dump(), "financial_year": "FY 2024-25"})
        return r["old_regime"]["total_tax"], r["new_regime"]["total_tax"]

    def unknown_fy(tc: TaxTestCase) -> tuple[int, int]:
        # The raw generated code accepted any FY and fell through to FY 2024-25 slabs;
        # the reviewed module now raises (loud), which this scenario verifies.
        r = engine._mod.calculate_tax_from_dict({**tc.input.model_dump(), "financial_year": "FY 2026-27"})
        return r["old_regime"]["total_tax"], r["new_regime"]["total_tax"]

    return {
        "change": "Re-run compile_rules_with_llm on FY 2025-26 text, diff against reviewed module, review, re-test",
        "updated": _score(cases, updated),
        "stale_module_compiled_for_fy24": _score(cases, stale),
        "unknown_fy_passed_in": _score(cases, unknown_fy),
    }


def llm_query_time_experiment(cases: list[TaxTestCase], client: GeminiClient | None, max_cases: int = 8) -> dict[str, Any]:
    """LLM at query time: the change is appending the Finance Act 2025 delta to the prompt."""
    base = {
        "change": (
            f"Append {len(FINANCE_ACT_2025_DELTA_FY_2025_26.strip().splitlines())} lines "
            f"({len(FINANCE_ACT_2025_DELTA_FY_2025_26)} chars) of Finance Act 2025 text to the prompt; no code change"
        ),
    }
    if client is None:
        return {**base, "status": "skipped_no_api_key"}

    import json

    from project_a.llm_engine.tax_llm_engine import _SYSTEM_PROMPT, LLMCalculationOutput, TaxLLMEngine

    subset = cases[:max_cases]
    engine = TaxLLMEngine(client=client)

    def updated(tc: TaxTestCase) -> tuple[int, int]:
        out, _ = engine.calculate(tc.input)
        return out.old_regime.total_tax, out.new_regime.total_tax

    def stale(tc: TaxTestCase) -> tuple[int, int]:
        prompt = (
            f"OFFICIAL STATUTORY RULES:\n{OFFICIAL_RULES_FY_2024_25}\n\n"
            f"TAXPAYER STRUCTURED INPUT:\n{json.dumps(tc.input.model_dump(), indent=2)}\n\n"
            "Compute Old and New regime tax step-by-step and output ONLY the JSON object."
        )
        raw, _ = client.generate_json(prompt=prompt, system_instruction=_SYSTEM_PROMPT)
        out = LLMCalculationOutput.model_validate(raw)
        return out.old_regime.total_tax, out.new_regime.total_tax

    try:
        return {
            **base,
            "status": "completed",
            "updated": _score(subset, updated),
            "stale_prompt_fy24_text": _score(subset, stale),
        }
    except QuotaExhaustedError as exc:
        return {**base, "status": "quota_exhausted", "reason": str(exc)}


def run_law_change_experiment(run_llm: bool = True) -> dict[str, Any]:
    cases = [c for c in load_test_cases() if c.input.financial_year == FY25]
    client: GeminiClient | None = None
    if run_llm:
        try:
            client = GeminiClient(min_delay_sec=6.5)
        except MissingAPIKeyError:
            client = None
    return {
        "fy25_cases": len(cases),
        "hand_coded_rules": hand_coded_experiment(cases),
        "llm_compiled_rules": compiled_experiment(cases),
        "llm_at_query_time": llm_query_time_experiment(cases, client),
    }


if __name__ == "__main__":
    import json

    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run_law_change_experiment(run_llm=False), indent=2))
