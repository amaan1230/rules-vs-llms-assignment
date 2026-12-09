"""Benchmark runner for Project A (hand-coded rules vs LLM at query time vs LLM-compiled rules).

Measures, per implementation:
- rupee-exact accuracy on the structured suite (all 250 for deterministic engines; a
  30-case stratified subset for the live LLM because of Gemini free-tier quotas),
- 10x determinism on one identical input,
- latency (mean / p50 / p95),
- cost per 1,000 requests (free tier = $0; pay-as-you-go projected from measured tokens),
- rupee-level auditability: does every component of the total reconcile to a named clause?
Plus the plain-language parsers (50 cases) and the Task 5 law-change experiment.

Output: results/project_a_results.json
"""

from __future__ import annotations

import json
import logging
import statistics
import time
from pathlib import Path
from typing import Any

from common.gemini_client import GeminiClient, MissingAPIKeyError, QuotaExhaustedError, estimate_payg_cost
from project_a.data.plain_language_cases import PLAIN_LANGUAGE_CASES
from project_a.data.plain_language_holdout import HOLDOUT_CASES
from project_a.data.test_cases import TaxTestCase, load_official_itd_snapshot, load_test_cases
from project_a.hybrid_engine.compiled_rules_engine import CompiledRulesEngine, compile_rules_with_llm
from project_a.law_change.law_change_experiment import run_law_change_experiment
from project_a.llm_engine.tax_llm_engine import LLMRegimeBreakdown, TaxLLMEngine
from project_a.parser.nl_parser import DeterministicNLParser, GeminiNLParser
from project_a.rules_engine.calculator import TaxRulesEngine
from project_a.rules_engine.models import RegimeResult, TaxInput

logger = logging.getLogger(__name__)
_ROOT = Path(__file__).resolve().parents[2]

# Gemini free tier allows ~10 requests/minute on Flash; 6.5 s spacing stays under it.
FREE_TIER_DELAY_SEC = 6.5

DETERMINISM_INPUT = TaxInput(
    financial_year="FY 2024-25", gross_salary=1_800_000, basic_salary=900_000,
    hra_received=360_000, rent_paid=300_000, is_metro=True, section_80c=150_000,
    section_80ccd_1b=50_000, health_insurance_self=25_000, health_insurance_parents=50_000,
    parents_senior_citizen=True, home_loan_interest=200_000,
)


def _pct(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 4)


def _latency(values: list[float]) -> dict[str, float]:
    return {
        "mean_latency_ms": round(statistics.mean(values), 4) if values else 0.0,
        "p50_latency_ms": _pct(values, 50),
        "p95_latency_ms": _pct(values, 95),
    }


def stratified_cases(cases: list[TaxTestCase], max_cases: int = 30) -> list[TaxTestCase]:
    """Round-robin across categories so the LLM subset covers every kind of edge case."""
    by_cat: dict[str, list[TaxTestCase]] = {}
    for c in cases:
        by_cat.setdefault(c.category, []).append(c)
    selected: list[TaxTestCase] = []
    idx = 0
    while len(selected) < max_cases and any(idx < len(v) for v in by_cat.values()):
        for cat in sorted(by_cat):
            if idx < len(by_cat[cat]) and len(selected) < max_cases:
                selected.append(by_cat[cat][idx])
        idx += 1
    return selected


def rules_result_reconciles(r: RegimeResult) -> bool:
    """Every rupee of the total must be backed by a clause carrying that exact amount."""
    by_id: dict[str, int] = {}
    for c in r.clauses:
        by_id[c.clause_id] = by_id.get(c.clause_id, 0) + c.amount
    total_ok = r.total_tax == r.slab_tax - r.rebate_87a - r.marginal_relief_87a + r.surcharge + r.cess
    parts = [
        (r.rebate_87a, by_id.get("Sec 87A", 0)),
        (r.marginal_relief_87a, by_id.get("Sec 87A Proviso", 0)),
        (r.cess, by_id.get("Health & Education Cess", 0)),
        (r.surcharge, by_id.get("Surcharge", 0) - by_id.get("Surcharge Marginal Relief", 0)),
        (r.hra_exemption, by_id.get("Sec 10(13A) / Rule 2A", 0)),
    ]
    slab_ids = ("Sec 115BAC Slab", "First Schedule Slab")
    slab_sum = sum(c.amount for c in r.clauses if c.clause_id in slab_ids)
    # each band is truncated separately, the total once: allow < 1 rupee per band
    n_bands = sum(1 for c in r.clauses if c.clause_id in slab_ids)
    slab_ok = 0 <= r.slab_tax - slab_sum <= n_bands
    return total_ok and slab_ok and all(a == b for a, b in parts)


def llm_result_self_consistent(r: LLMRegimeBreakdown) -> bool:
    """LLM output can only be checked for internal arithmetic; its clause list is free text."""
    return r.total_tax == r.slab_tax - r.rebate_87a - r.marginal_relief_87a + r.surcharge + r.cess


def benchmark_deterministic_engines(cases: list[TaxTestCase]) -> dict[str, Any]:
    rules, compiled = TaxRulesEngine(), CompiledRulesEngine()
    out: dict[str, Any] = {}
    for name, run, audit in (
        ("hand_coded_rules", lambda x: rules.compare(x), lambda r: rules_result_reconciles(r.old_regime) and rules_result_reconciles(r.new_regime)),
        # compiled module returns clause *names* only, no per-clause amounts
        ("llm_compiled_rules", lambda x: compiled.compare(x), lambda r: False),
    ):
        lat: list[float] = []
        exact = audited = 0
        failures: list[str] = []
        for tc in cases:
            t0 = time.perf_counter()
            res = run(tc.input)
            lat.append((time.perf_counter() - t0) * 1000.0)
            if isinstance(res, dict):
                got = (res["old_regime"]["total_tax"], res["new_regime"]["total_tax"], res["recommended_regime"])
            else:
                got = (res.old_regime.total_tax, res.new_regime.total_tax, res.recommended_regime)
            if got == (tc.expected.old_total_tax, tc.expected.new_total_tax, tc.expected.recommended_regime):
                exact += 1
            else:
                failures.append(tc.case_id)
            audited += bool(audit(res))
        det = {json.dumps(r if isinstance(r, dict) else r.model_dump(), sort_keys=True)
               for r in (run(DETERMINISM_INPUT) for _ in range(10))}
        out[name] = {
            "cases_evaluated": len(cases),
            "rupee_exact_matches": exact,
            "accuracy_pct": round(100.0 * exact / len(cases), 2),
            "failures": failures[:10],
            "determinism_10x": len(det) == 1,
            "unique_10x_outputs": len(det),
            **_latency(lat),
            "cost_per_1000_requests_usd": 0.0,
            "rupee_traceable_pct": round(100.0 * audited / len(cases), 2),
        }
    return out


def benchmark_llm_engine(cases: list[TaxTestCase], client: GeminiClient, max_cases: int = 30) -> dict[str, Any]:
    engine = TaxLLMEngine(client=client)
    subset = stratified_cases(cases, max_cases=max_cases)
    lat: list[float] = []
    tok_in: list[int] = []
    tok_out: list[int] = []
    exact = consistent = 0
    wrong: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    try:
        for tc in subset:
            try:
                out, m = engine.calculate(tc.input)
            except QuotaExhaustedError:
                raise
            except Exception as exc:  # noqa: BLE001 - schema / JSON errors are loud failures
                errors.append({"case_id": tc.case_id, "error": str(exc)[:200]})
                continue
            lat.append(m.latency_ms)
            tok_in.append(m.input_tokens)
            tok_out.append(m.output_tokens)
            consistent += llm_result_self_consistent(out.old_regime) and llm_result_self_consistent(out.new_regime)
            ok = (out.old_regime.total_tax, out.new_regime.total_tax, out.recommended_regime) == (
                tc.expected.old_total_tax, tc.expected.new_total_tax, tc.expected.recommended_regime)
            if ok:
                exact += 1
            else:
                wrong.append({
                    "case_id": tc.case_id, "category": tc.category,
                    "expected_old": tc.expected.old_total_tax, "llm_old": out.old_regime.total_tax,
                    "expected_new": tc.expected.new_total_tax, "llm_new": out.new_regime.total_tax,
                })

        det: list[tuple[int, int]] = []
        for _ in range(10):
            try:
                o, _m = engine.calculate(DETERMINISM_INPUT)
                det.append((o.old_regime.total_tax, o.new_regime.total_tax))
            except QuotaExhaustedError:
                raise
            except Exception as exc:  # noqa: BLE001
                det.append((-1, -1))
                logger.warning("determinism run failed: %s", exc)
    except QuotaExhaustedError as exc:
        return {"status": "quota_exhausted", "reason": str(exc)[:300], "cases_completed": len(lat),
                "rupee_exact_matches": exact}

    mean_in = statistics.mean(tok_in) if tok_in else 0.0
    mean_out = statistics.mean(tok_out) if tok_out else 0.0
    return {
        "status": "completed",
        "model": client.model,
        "cases_evaluated": len(subset),
        "rupee_exact_matches": exact,
        "accuracy_pct": round(100.0 * exact / len(subset), 2),
        "silent_wrong_answers": len(wrong),
        "loud_errors": len(errors),
        "wrong_answer_examples": wrong[:10],
        "error_examples": errors[:5],
        "determinism_10x": len(set(det)) == 1 and len(det) == 10,
        "unique_10x_outputs": len(set(det)),
        "det_10x_outputs": det,
        **_latency(lat),
        "mean_input_tokens": round(mean_in, 1),
        "mean_output_tokens": round(mean_out, 1),
        "cost_per_1000_requests_usd_free_tier": 0.0,
        "cost_per_1000_requests_usd_payg": round(estimate_payg_cost(client.model, int(mean_in * 1000), int(mean_out * 1000)), 4),
        "self_consistent_arithmetic_pct": round(100.0 * consistent / max(1, len(lat)), 2),
        "rupee_traceable_pct": 0.0,
        "traceability_note": "clause_trace is free text written by the model; amounts are not tied to clauses and cannot be verified without recomputing",
    }


def benchmark_one_time_compilation(cases: list[TaxTestCase], client: GeminiClient) -> dict[str, Any]:
    """Compile FY 2025-26 text with Gemini once; measure the UNREVIEWED module before human review."""
    out_path = _ROOT / "project_a" / "hybrid_engine" / "llm_generated_raw_fy25_26.py"
    try:
        _, m = compile_rules_with_llm("FY 2025-26", client=client, output_path=out_path)
    except QuotaExhaustedError as exc:
        return {"status": "quota_exhausted", "reason": str(exc)[:300]}
    try:
        raw = CompiledRulesEngine(module_path=out_path)
    except Exception as exc:  # noqa: BLE001
        return {"status": "generated_code_failed_to_import", "error": str(exc)[:300], "compile_latency_ms": m.latency_ms}
    ok = err = 0
    for tc in cases:
        try:
            r = raw.compare(tc.input)
            ok += (r["old_regime"]["total_tax"], r["new_regime"]["total_tax"]) == (tc.expected.old_total_tax, tc.expected.new_total_tax)
        except Exception:  # noqa: BLE001
            err += 1
    return {
        "status": "completed",
        "generated_file": str(out_path.relative_to(_ROOT)),
        "compile_latency_ms": m.latency_ms,
        "compile_input_tokens": m.input_tokens,
        "compile_output_tokens": m.output_tokens,
        "compile_cost_usd_payg": round(m.projected_payg_cost_usd, 6),
        "unreviewed_accuracy_pct_all_250": round(100.0 * ok / len(cases), 2),
        "unreviewed_runtime_errors": err,
    }


def _score_parser(parse, cases: list) -> dict[str, Any]:
    """Score a parser callable returning (ParsedQueryResult, metrics|None) on a case list."""
    lat: list[float] = []
    tin: list[int] = []
    tout: list[int] = []
    ok = guessed = wrong_values = 0
    by_style: dict[str, list[int]] = {}
    failures: list[str] = []
    for c in cases:
        t0 = time.perf_counter()
        try:
            res, m = parse(c.text)
        except QuotaExhaustedError:
            raise
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{c.case_id}: error {str(exc)[:80]}")
            continue
        lat.append(m.latency_ms if m else (time.perf_counter() - t0) * 1000)
        if m:
            tin.append(m.input_tokens)
            tout.append(m.output_tokens)
        hit = res.status == c.expected_status and (c.expected_input is None or res.tax_input == c.expected_input)
        ok += hit
        # the dangerous failure: a full answer where the user should have been asked
        guessed += c.expected_status != "complete" and res.status == "complete"
        # equally dangerous: a full answer built on mis-extracted numbers
        wrong_values += c.expected_status == "complete" and res.status == "complete" and not hit
        by_style.setdefault(c.style, [0, 0])
        by_style[c.style][0] += hit
        by_style[c.style][1] += 1
        if not hit:
            got = res.tax_input.model_dump(exclude_defaults=True) if res.tax_input else res.missing_fields
            failures.append(f"{c.case_id}: expected {c.expected_status}, got {res.status} {got}")
    out: dict[str, Any] = {
        "total_cases": len(cases), "exact_matches": ok,
        "accuracy_pct": round(100.0 * ok / len(cases), 2),
        "guessed_instead_of_asking": guessed,
        "silent_wrong_values": wrong_values,
        "by_style": {k: f"{v[0]}/{v[1]}" for k, v in by_style.items()},
        **_latency(lat),
        "failures": failures[:20],
    }
    if tin:
        out["mean_input_tokens"] = round(statistics.mean(tin), 1)
        out["mean_output_tokens"] = round(statistics.mean(tout), 1)
    return out


def benchmark_parsers(client: GeminiClient | None) -> dict[str, Any]:
    """Both parsers on the 50 development cases and the 20 held-out cases."""
    det = DeterministicNLParser()
    det_parse = lambda t: (det.parse(t), None)  # noqa: E731
    out: dict[str, Any] = {
        "deterministic_parser": {
            "dev_50": _score_parser(det_parse, PLAIN_LANGUAGE_CASES),
            "holdout_20": _score_parser(det_parse, HOLDOUT_CASES),
            "cost_per_1000_requests_usd": 0.0,
        }
    }
    if client is None:
        out["gemini_parser"] = {"status": "skipped_no_api_key"}
        return out
    gem = GeminiNLParser(client=client)
    try:
        dev = _score_parser(gem.parse, PLAIN_LANGUAGE_CASES)
        hold = _score_parser(gem.parse, HOLDOUT_CASES)
    except QuotaExhaustedError as exc:
        out["gemini_parser"] = {"status": "quota_exhausted", "reason": str(exc)[:200]}
        return out
    out["gemini_parser"] = {
        "status": "completed", "model": client.model, "dev_50": dev, "holdout_20": hold,
        "cost_per_1000_requests_usd_payg": round(estimate_payg_cost(
            client.model, int(dev.get("mean_input_tokens", 0) * 1000), int(dev.get("mean_output_tokens", 0) * 1000)), 4),
    }
    return out


def run_all_project_a(run_llm: bool = True) -> dict[str, Any]:
    """Run every Project A measurement and persist results/project_a_results.json."""
    cases = load_test_cases()
    itd = load_official_itd_snapshot()
    client: GeminiClient | None = None
    if run_llm:
        try:
            client = GeminiClient(min_delay_sec=FREE_TIER_DELAY_SEC)
        except MissingAPIKeyError as exc:
            logger.warning("LLM benchmarks skipped: %s", exc)

    report: dict[str, Any] = {
        "total_test_cases": len(cases),
        "cases_by_category": {cat: sum(1 for c in cases if c.category == cat) for cat in sorted({c.category for c in cases})},
        "plain_language_cases": len(PLAIN_LANGUAGE_CASES),
        "plain_language_holdout_cases": len(HOLDOUT_CASES),
        "official_itd_verified": {"total": itd["total_verified"], "exact_matches": itd["exact_matches"]},
        "deterministic_engines": benchmark_deterministic_engines(cases),
        "parsers": benchmark_parsers(client),
        "llm_at_query_time": benchmark_llm_engine(cases, client) if client else {"status": "skipped_no_api_key"},
        "one_time_compilation": benchmark_one_time_compilation(cases, client) if client else {"status": "skipped_no_api_key"},
        "law_change": run_law_change_experiment(run_llm=client is not None),
    }
    if client:
        report["llm_usage_total"] = client.accumulator.summary()
    out_file = _ROOT / "results" / "project_a_results.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(json.dumps(run_all_project_a(run_llm=True), indent=2)[:4000])
