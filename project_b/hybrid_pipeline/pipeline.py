"""Task 5: the hybrid data-quality pipeline.

Stage 0  schema gate (rules, per batch)         a, b  -> a failing batch is quarantined, nothing else runs
Stage 1  row rules (every row)                  c, d, e, f, h, i, k(keyword), l(phone/email/cue-word names)
Stage 2  batch statistics (per batch)           g (per-agency null baseline), j, k, l (vocabulary novelty)
Stage 3  LLM adjudication (only flagged rows)   j, l rows flagged by stage 2 but not by a rule
         -> confirmed alerts go out, rejected ones are dropped. Without an API key stage 3 is
            skipped and those rows are routed to a human review queue instead (counted).

Which family owns which check is the measured winner in results/project_b_results.json
(see DECISION_MATRIX.md). The routing table below is the single place to change it.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from common.gemini_client import GeminiClient, QuotaExhaustedError, default_model, estimate_payg_cost
from project_b.common import PROBLEM_TYPES, DetectionResult
from project_b.corruption_injector.injector import inject
from project_b.llm_detectors.llm_review import CONFIRM_PROMPT, llm_confirm
from project_b.rule_detectors.rules import RULES, RuleReference
from project_b.statistical_detectors.stats import STATS, StatsModel

logger = logging.getLogger(__name__)

SCHEMA_GATE = ["a_column_renamed_or_dropped", "b_column_type_change"]
ROW_RULES = [
    "c_date_format_switch", "d_lat_lon_swapped", "e_exact_duplicates", "f_near_duplicates",
    "h_closed_before_created", "i_zip_borough_mismatch", "k_resolution_contradicts_status", "l_pii_in_free_text",
]
BATCH_STATS = [
    "g_agency_null_spike", "j_complaint_descriptor_mismatch", "k_resolution_contradicts_status", "l_pii_in_free_text",
]
# k was adjudicated too in the first measured run: the LLM cut k recall from 84% to 55% while the
# classifier's false-alarm rate was already 0.03%, so k flags are now accepted without the LLM.
LLM_ADJUDICATED = ["j_complaint_descriptor_mismatch", "l_pii_in_free_text"]
LLM_ITEMS_PER_CALL = 25
_FIELDS = {
    "j_complaint_descriptor_mismatch": ["complaint_type", "descriptor"],
    "k_resolution_contradicts_status": ["status", "resolution_description"],
    "l_pii_in_free_text": ["descriptor", "resolution_description"],
}


@dataclass
class PipelineOutput:
    quarantined: bool
    flagged: dict[str, set[int]] = field(default_factory=dict)
    sent_to_llm: int = 0
    llm_rejected: int = 0
    human_queue: int = 0
    llm_calls: int = 0
    llm_tokens_in: int = 0
    llm_tokens_out: int = 0
    est_prompt_chars: int = 0  # size of the stage-3 prompts, for a cost estimate without an API key
    seconds_deterministic: float = 0.0


class HybridPipeline:
    def __init__(self, rule_ref: RuleReference, stats: StatsModel, client: GeminiClient | None = None) -> None:
        self.rule_ref, self.stats, self.client = rule_ref, stats, client

    def run(self, df: pd.DataFrame) -> PipelineOutput:
        t0 = time.perf_counter()
        gate = [RULES[pt](df, self.rule_ref) for pt in SCHEMA_GATE]
        if any(r.batch_flag for r in gate):
            return PipelineOutput(True, {r.problem_type: {-1} for r in gate if r.batch_flag},
                                  seconds_deterministic=time.perf_counter() - t0)
        rules: dict[str, DetectionResult] = {pt: RULES[pt](df, self.rule_ref) for pt in ROW_RULES}
        stats: dict[str, DetectionResult] = {pt: STATS[pt](df, self.stats) for pt in BATCH_STATS}
        out = PipelineOutput(False, seconds_deterministic=time.perf_counter() - t0)
        for pt in PROBLEM_TYPES:
            if pt in SCHEMA_GATE:
                continue
            confirmed = set(rules[pt].flagged_rows) if pt in rules else set()
            if pt in stats and pt not in LLM_ADJUDICATED:
                confirmed |= stats[pt].flagged_rows | ({-1} if stats[pt].batch_flag and not stats[pt].flagged_rows else set())
            out.flagged[pt] = confirmed
        # Stage 3: only rows that a statistic flagged and no rule already proved
        pending = [(pt, i) for pt in LLM_ADJUDICATED for i in sorted(stats[pt].flagged_rows - out.flagged[pt])]
        out.sent_to_llm = len(pending)
        item_json = [json.dumps({"id": k, "code": pt[0], "row": {c: df.at[i, c] for c in _FIELDS[pt] if c in df.columns}},
                                default=str, ensure_ascii=False) for k, (pt, i) in enumerate(pending)]
        n_calls = -(-len(pending) // LLM_ITEMS_PER_CALL)
        out.est_prompt_chars = sum(len(x) for x in item_json) + n_calls * len(CONFIRM_PROMPT)
        if self.client is None:
            out.human_queue = len(pending)
            for pt, i in pending:  # unadjudicated suspicions still count as alerts (to a human)
                out.flagged[pt].add(i)
            return out
        for start in range(0, len(pending), LLM_ITEMS_PER_CALL):
            chunk = pending[start:start + LLM_ITEMS_PER_CALL]
            items = [{"id": k, "code": pt[0], "row": {c: df.at[i, c] for c in _FIELDS[pt] if c in df.columns}}
                     for k, (pt, i) in enumerate(chunk)]
            try:
                verdicts, m = llm_confirm(items, self.client)
            except QuotaExhaustedError:
                out.human_queue += len(chunk)
                for pt, i in chunk:
                    out.flagged[pt].add(i)
                continue
            out.llm_calls += 1
            out.llm_tokens_in += m.input_tokens
            out.llm_tokens_out += m.output_tokens
            for k, (pt, i) in enumerate(chunk):
                real, _ = verdicts.get(k, (True, "no verdict: keep"))  # missing verdict -> keep the alert
                if real:
                    out.flagged[pt].add(i)
                else:
                    out.llm_rejected += 1
        return out


MIX_ORDER = [
    "g_agency_null_spike", "c_date_format_switch", "d_lat_lon_swapped", "h_closed_before_created",
    "i_zip_borough_mismatch", "j_complaint_descriptor_mismatch", "k_resolution_contradicts_status",
    "l_pii_in_free_text", "e_exact_duplicates", "f_near_duplicates",
]


def evaluate_hybrid(ctx: dict[str, Any], client: GeminiClient | None, n_batches: int = 4, rate: float = 0.02) -> dict[str, Any]:
    """End-to-end: batches carrying ten problem types at once, plus schema-broken and clean batches."""
    pipe = HybridPipeline(ctx["rule_ref"], ctx["stats_model"], client)
    rng = np.random.default_rng(7)
    eval_batches = ctx["eval_batches"][:n_batches]
    per_type = {pt: {"tp": 0, "n": 0, "batches_detected": 0, "batches": 0} for pt in PROBLEM_TYPES}
    totals = {"rows": 0, "seconds": 0.0, "sent_to_llm": 0, "llm_rejected": 0, "human_queue": 0,
              "llm_calls": 0, "tok_in": 0, "tok_out": 0, "false_alarm_rows": 0, "clean_rows": 0, "est_chars": 0}

    def account(o: PipelineOutput, rows: int) -> None:
        totals["rows"] += rows
        totals["seconds"] += o.seconds_deterministic
        for k in ("sent_to_llm", "llm_rejected", "human_queue", "llm_calls"):
            totals[k] += getattr(o, k)
        totals["tok_in"] += o.llm_tokens_in
        totals["tok_out"] += o.llm_tokens_out
        totals["est_chars"] += o.est_prompt_chars

    for b in eval_batches:
        df = b
        truths = {}
        for pt in MIX_ORDER:
            df, t = inject(df, pt, rate, rng, ctx["inj_ref"])
            truths[pt] = t
        o = pipe.run(df)
        account(o, len(df))
        all_truth = set().union(*[t.rows for t in truths.values()])
        for pt, t in truths.items():
            got = o.flagged.get(pt, set())
            if PROBLEM_TYPES[pt]["level"] == "batch":
                per_type[pt]["batches"] += 1
                per_type[pt]["batches_detected"] += bool(got)
            else:
                per_type[pt]["tp"] += len(got & t.rows)
                per_type[pt]["n"] += len(t.rows)
        flagged_any = set().union(*[s for s in o.flagged.values()]) - {-1}
        totals["false_alarm_rows"] += len(flagged_any - all_truth)
        totals["clean_rows"] += len(df) - len(all_truth)
        # schema problems arrive in separate batches and must be quarantined
        for pt in SCHEMA_GATE:
            bad, _ = inject(b, pt, rate, rng, ctx["inj_ref"])
            o2 = pipe.run(bad)
            account(o2, len(bad))
            per_type[pt]["batches"] += 1
            per_type[pt]["batches_detected"] += o2.quarantined

    clean_fa_rows = clean_rows = 0
    clean_fa_by_type: dict[str, int] = {}
    for b in eval_batches:
        o = pipe.run(b)
        account(o, len(b))
        clean_fa_rows += len(set().union(*[s for s in o.flagged.values()]) - {-1})
        clean_rows += len(b)
        for pt, rows in o.flagged.items():
            clean_fa_by_type[pt] = clean_fa_by_type.get(pt, 0) + len(rows - {-1})

    det_rows_per_sec = totals["rows"] / totals["seconds"] if totals["seconds"] else 0.0
    llm_share = totals["sent_to_llm"] / totals["rows"]
    if totals["llm_calls"]:
        tok_per_item_in = totals["tok_in"] / max(1, totals["sent_to_llm"] - totals["human_queue"])
        tok_per_item_out = totals["tok_out"] / max(1, totals["sent_to_llm"] - totals["human_queue"])
    else:  # estimate: ~4 characters per token; ~30 output tokens per verdict
        tok_per_item_in = totals["est_chars"] / 4 / max(1, totals["sent_to_llm"])
        tok_per_item_out = 30.0
    llm_cost_per_m = estimate_payg_cost(default_model(), int(llm_share * 1e6 * tok_per_item_in), int(llm_share * 1e6 * tok_per_item_out))
    det_cost_per_m = 1e6 / det_rows_per_sec / 3600 * 0.05 if det_rows_per_sec else 0.0
    return {
        "status": "completed_with_llm" if client and totals["llm_calls"] else "completed_without_llm_stage3_routed_to_human_queue",
        "batches": len(eval_batches), "injection_rate_per_type": rate,
        "per_type": {
            pt: ({"detection_rate": round(v["tp"] / v["n"], 3) if v["n"] else None, "injected_rows": v["n"]}
                 if PROBLEM_TYPES[pt]["level"] == "row"
                 else {"detection_rate": round(v["batches_detected"] / v["batches"], 3) if v["batches"] else None, "batches": v["batches"]})
            for pt, v in per_type.items()
        },
        "false_alarm_rows_in_corrupted_batches": totals["false_alarm_rows"],
        "false_alarm_rate_corrupted_batches": round(totals["false_alarm_rows"] / max(1, totals["clean_rows"]), 5),
        "false_alarm_rate_clean_batches": round(clean_fa_rows / max(1, clean_rows), 5),
        "false_alarm_rows_clean_batches_by_type": {k: v for k, v in clean_fa_by_type.items() if v},
        "rows_processed": totals["rows"],
        "deterministic_rows_per_sec": round(det_rows_per_sec),
        "share_of_rows_sent_to_llm": round(llm_share, 5),
        "llm_calls": totals["llm_calls"],
        "llm_rejected_alerts": totals["llm_rejected"],
        "human_review_queue_rows": totals["human_queue"],
        "tokens_per_llm_item": {"in": round(tok_per_item_in, 1), "out": round(tok_per_item_out, 1),
                                "measured": bool(totals["llm_calls"])},
        "cost_per_million_rows_usd": {
            "deterministic_compute": round(det_cost_per_m, 4),
            "llm_payg": round(llm_cost_per_m, 4),
            "total": round(det_cost_per_m + llm_cost_per_m, 4),
        },
    }
