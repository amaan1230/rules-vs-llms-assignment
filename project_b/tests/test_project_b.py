"""Tests for Project B: injector ground truth, detectors and the hybrid pipeline."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from project_b.common import PROBLEM_TYPES, Alert
from project_b.corruption_injector.injector import InjectionReference, inject
from project_b.hybrid_pipeline.pipeline import HybridPipeline
from project_b.rule_detectors.rules import RULES, RuleReference
from project_b.statistical_detectors.stats import STATS, StatsModel


@pytest.fixture(scope="module")
def ctx() -> dict:
    from project_b.benchmarks.run_benchmarks import BATCH, SEED, clean_pool
    from project_b.common import load_raw

    pool, _ = clean_pool(load_raw())
    pool = pool.sample(frac=1.0, random_state=SEED).reset_index(drop=True)
    ref, ev = pool.iloc[:8000].reset_index(drop=True), pool.iloc[8000:8000 + BATCH].reset_index(drop=True)
    return {
        "batch": ev,
        "rule_ref": RuleReference.from_frame(ref),
        "stats": StatsModel.fit(ref),
        "inj": InjectionReference.from_frame(ref),
    }


def test_twelve_problem_types_covered_by_every_family() -> None:
    assert len(PROBLEM_TYPES) == 12
    assert set(RULES) == set(STATS) == set(PROBLEM_TYPES)


@pytest.mark.parametrize("pt", list(PROBLEM_TYPES))
def test_injector_is_seeded_and_labels_truth(ctx: dict, pt: str) -> None:
    a, ta = inject(ctx["batch"], pt, 0.05, np.random.default_rng(1), ctx["inj"])
    b, tb = inject(ctx["batch"], pt, 0.05, np.random.default_rng(1), ctx["inj"])
    pd.testing.assert_frame_equal(a, b)
    assert ta.rows == tb.rows
    if PROBLEM_TYPES[pt]["level"] == "row":
        assert ta.rows, f"{pt} injected nothing"
    assert not a.equals(ctx["batch"])


@pytest.mark.parametrize("pt", [p for p in PROBLEM_TYPES if p not in {
    "k_resolution_contradicts_status", "l_pii_in_free_text", "g_agency_null_spike"}])
def test_rules_catch_their_problem_type(ctx: dict, pt: str) -> None:
    bad, truth = inject(ctx["batch"], pt, 0.05, np.random.default_rng(3), ctx["inj"])
    res = RULES[pt](bad, ctx["rule_ref"])
    assert res.batch_flag
    if truth.rows:
        assert truth.rows <= res.flagged_rows


def test_rules_have_no_alerts_on_clean_batch_for_deterministic_checks(ctx: dict) -> None:
    for pt in ["a_column_renamed_or_dropped", "b_column_type_change", "c_date_format_switch",
               "d_lat_lon_swapped", "e_exact_duplicates", "h_closed_before_created", "i_zip_borough_mismatch"]:
        assert not RULES[pt](ctx["batch"], ctx["rule_ref"]).batch_flag, pt


def test_stats_null_spike_respects_agency_baseline(ctx: dict) -> None:
    # The fixed-threshold rule fires on DHS (descriptor normally ~90% null); the per-agency test must not.
    batch = ctx["batch"]
    if (batch["agency"] == "DHS").sum() >= 20:
        assert STATS["g_agency_null_spike"](batch, ctx["stats"]).batch_flag is False
    bad, _ = inject(batch, "g_agency_null_spike", 0.05, np.random.default_rng(5), ctx["inj"])
    assert STATS["g_agency_null_spike"](bad, ctx["stats"]).batch_flag


def test_pii_rule_ignores_agency_hotlines(ctx: dict) -> None:
    df = ctx["batch"].head(3).copy()
    df.loc[0, "resolution_description"] = "If you are outside of New York City, please call (212) NEW-YORK (212-639-9675)."
    df.loc[1, "resolution_description"] = "Caller can be reached at 718-555-0142."
    res = RULES["l_pii_in_free_text"](df, ctx["rule_ref"])
    assert 0 not in res.flagged_rows and 1 in res.flagged_rows


def test_alert_explainability_score() -> None:
    a = Alert("h_closed_before_created", "rules", "x", rows=[1], column="closed_date", observed="a", expected="b")
    assert a.explainability_score() == 4
    assert Alert("h_closed_before_created", "llm", "x").explainability_score() == 0


def test_hybrid_quarantines_schema_breaks_and_runs_without_llm(ctx: dict) -> None:
    pipe = HybridPipeline(ctx["rule_ref"], ctx["stats"], client=None)
    bad, _ = inject(ctx["batch"], "a_column_renamed_or_dropped", 0.05, np.random.default_rng(9), ctx["inj"])
    assert pipe.run(bad).quarantined
    out = pipe.run(ctx["batch"])
    assert not out.quarantined and out.llm_calls == 0 and out.human_queue == out.sent_to_llm
