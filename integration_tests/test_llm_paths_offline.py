"""Exercise every Gemini code path with a fake client, so a real run cannot crash halfway.

The fake returns schema-valid JSON (and a copy of the reviewed module for compilation);
these tests check plumbing and accounting, not LLM quality.
"""

from __future__ import annotations

import json
from pathlib import Path

from common.gemini_client import LLMCallMetrics, LLMUsageAccumulator


class FakeGemini:
    model = "gemini-2.5-flash"

    def __init__(self) -> None:
        self.accumulator = LLMUsageAccumulator()

    def _m(self) -> LLMCallMetrics:
        m = LLMCallMetrics(self.model, 1.0, 100, 20, 120, 0.0, 0.00003)
        self.accumulator.add(m)
        return m

    def generate_text(self, prompt: str, system_instruction: str | None = None, temperature: float = 0.0):
        src = Path(__file__).resolve().parents[1] / "project_a" / "hybrid_engine" / "reviewed_compiled_rules.py"
        return "```python\n" + src.read_text(encoding="utf-8") + "\n```", self._m()

    def generate_json(self, prompt: str, system_instruction: str | None = None, temperature: float = 0.0):
        sp = system_instruction or ""
        if "income tax computation engine" in sp.lower():
            reg = {"taxable_income": 0, "slab_tax": 0, "cess": 0, "total_tax": 0, "clause_trace": ["Sec 87A"]}
            return {"old_regime": reg, "new_regime": reg, "recommended_regime": "equal", "savings": 0}, self._m()
        if "intake parser" in sp:
            return {"financial_year": None, "gross_salary": None, "age": None, "is_resident": None}, self._m()
        if "adjudicate" in sp:
            ids = [json.loads(line)["id"] for line in prompt.splitlines()[1:] if line.strip()]
            return {"verdicts": [{"id": i, "real": i % 2 == 0, "reason": "fake"} for i in ids]}, self._m()
        return {"batch_issues": [{"code": "a", "column": "x", "explanation": "fake"}],
                "row_issues": [{"row": 0, "code": "h", "column": "closed_date", "explanation": "fake"},
                               {"row": 99999, "code": "h", "explanation": "hallucinated row id"}]}, self._m()


def test_project_a_llm_paths(tmp_path: Path) -> None:
    from project_a.benchmarks.run_benchmarks import benchmark_llm_engine, benchmark_one_time_compilation, benchmark_parsers
    from project_a.data.test_cases import load_test_cases
    from project_a.law_change.law_change_experiment import llm_query_time_experiment

    cases = load_test_cases()
    fake = FakeGemini()
    r = benchmark_llm_engine(cases, fake, max_cases=3)  # type: ignore[arg-type]
    assert r["status"] == "completed" and r["cases_evaluated"] == 3 and len(r["det_10x_outputs"]) == 10
    c = benchmark_one_time_compilation(cases, fake)  # type: ignore[arg-type]
    assert c["status"] == "completed" and c["unreviewed_accuracy_pct_all_250"] == 100.0
    p = benchmark_parsers(fake)  # type: ignore[arg-type]
    assert p["gemini_parser"]["status"] == "completed"
    q = llm_query_time_experiment([x for x in cases if x.input.financial_year == "FY 2025-26"], fake, max_cases=2)  # type: ignore[arg-type]
    assert q["status"] == "completed"


def test_project_b_llm_paths() -> None:
    import numpy as np

    from project_b.benchmarks.run_benchmarks import BATCH, SEED, clean_pool, evaluate_llm
    from project_b.common import load_raw
    from project_b.corruption_injector.injector import InjectionReference
    from project_b.hybrid_pipeline.pipeline import evaluate_hybrid
    from project_b.rule_detectors.rules import RuleReference
    from project_b.statistical_detectors.stats import StatsModel

    pool, _ = clean_pool(load_raw())
    pool = pool.sample(frac=1.0, random_state=SEED).reset_index(drop=True)
    ref = pool.iloc[:6000].reset_index(drop=True)
    ev = [pool.iloc[6000 + i * BATCH: 6000 + (i + 1) * BATCH].reset_index(drop=True) for i in range(2)]
    ctx = {"eval_batches": ev, "rule_ref": RuleReference.from_frame(ref), "stats_model": StatsModel.fit(ref),
           "inj_ref": InjectionReference.from_frame(ref)}
    fake = FakeGemini()
    r = evaluate_llm(ev, ctx["inj_ref"], fake)  # type: ignore[arg-type]
    assert r["status"] == "completed" and len(r["per_type"]) == 12
    h = evaluate_hybrid(ctx, fake, n_batches=1)  # type: ignore[arg-type]
    assert h["status"] == "completed_with_llm" and h["llm_calls"] > 0 and h["llm_rejected_alerts"] > 0
    assert np.isfinite(h["cost_per_million_rows_usd"]["total"])
