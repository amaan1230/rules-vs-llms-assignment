"""Tasks 3-4: measure every detector family on every problem type.

Protocol
1. Clean pool = raw 2023 sample minus rows carrying the real issues found by the profiler.
2. Split the clean pool 50/50 (seeded): reference (fits stats models, allowlists, injector
   pools) and evaluation (cut into 1,000-row batches).
3. For each problem type and each evaluation batch: inject at RATE, run the detector.
   Row-level types: detection rate = injected rows flagged / injected rows.
   Batch-level types (a, b, g): detection rate = corrupted batches flagged / batches.
4. False-alarm rate = rows (or batches) flagged on the *uncorrupted* evaluation batches.
5. Also: alert rate on raw, uncleaned batches (what the team would actually see), laptop
   throughput, cost per million rows, and an explainability score per alert.
6. LLM review (if GEMINI_API_KEY is set): one corrupted sample per type + clean samples.

Output: results/project_b_results.json
"""

from __future__ import annotations

import json
import logging
import statistics
import time
from typing import Any, Callable

import numpy as np
import pandas as pd

from common.gemini_client import GeminiClient, MissingAPIKeyError, QuotaExhaustedError, default_model, estimate_payg_cost
from project_b.common import (
    EMAIL_RE, PHONE_RE, PROBLEM_TYPES, RESULTS_DIR, DetectionResult, batches, load_raw, to_typed, zip_borough_ok,
)
from project_b.corruption_injector.injector import InjectionReference, inject
from project_b.llm_detectors.llm_review import build_prompt, llm_review
from project_b.rule_detectors.rules import RULES, RuleReference, check_near_duplicates, check_resolution_status
from project_b.statistical_detectors.stats import STATS, StatsModel

logger = logging.getLogger(__name__)
SEED = 2023
RATE = 0.05
BATCH = 1_000
N_EVAL_BATCHES = 10
LLM_SAMPLE_ROWS = 30
# Laptop compute priced like a cloud vCPU so rules/stats and LLM costs are comparable.
VCPU_USD_PER_HOUR = 0.05


def clean_pool(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Remove rows with real, already-present issues so injected problems are the only problems."""
    df = to_typed(raw)
    created = pd.to_datetime(df["created_date"], errors="coerce", format="ISO8601")
    closed = pd.to_datetime(df["closed_date"], errors="coerce", format="ISO8601")
    text = df["descriptor"].fillna("") + " " + df["resolution_description"].fillna("")
    zip_ok = pd.Series([zip_borough_ok(z, b) for z, b in zip(df["incident_zip"], df["borough"])])
    near_mask = pd.Series(df.index.isin(list(check_near_duplicates(df, None).flagged_rows)), index=df.index)  # type: ignore[arg-type]
    contradict = pd.Series(False, index=df.index)
    contradict.loc[list(check_resolution_status(df, None).flagged_rows)] = True  # type: ignore[arg-type]
    masks = {
        "closed_before_created": closed < created,
        "zip_borough_mismatch": zip_ok == False,  # noqa: E712
        "borough_unspecified": df["borough"].str.upper() == "UNSPECIFIED",
        "zip_or_latlon_missing": df["incident_zip"].isna() | df["latitude"].isna(),
        "phone_or_email_in_text": text.str.contains(PHONE_RE) | text.str.contains(EMAIL_RE),
        "near_duplicate": near_mask,
        "status_resolution_contradiction": contradict,
    }
    drop = pd.Series(False, index=df.index)
    for m in masks.values():
        drop |= m.fillna(False).astype(bool)
    return df.loc[~drop].reset_index(drop=True), {k: int(v.fillna(False).sum()) for k, v in masks.items()}


def _score(result: DetectionResult, truth_rows: set[int], level: str) -> dict[str, Any]:
    if level == "batch":
        return {"detected": bool(result.batch_flag)}
    hit = result.flagged_rows & truth_rows
    return {"tp": len(hit), "n_truth": len(truth_rows), "flagged": len(result.flagged_rows)}


def _explain(results: list[DetectionResult]) -> tuple[float, str]:
    alerts = [a for r in results for a in r.alerts]
    if not alerts:
        return 0.0, ""
    return round(statistics.mean(a.explainability_score() for a in alerts), 2), alerts[0].message


def evaluate_family(
    name: str,
    detectors: dict[str, Callable],
    model: Any,
    clean_batches: list[pd.DataFrame],
    raw_batches: list[pd.DataFrame],
    inj_ref: InjectionReference,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for pt, fn in detectors.items():
        level = PROBLEM_TYPES[pt]["level"]
        rng = np.random.default_rng(SEED + list(PROBLEM_TYPES).index(pt))  # stable across runs
        tp = n_truth = flagged_corrupt = detected = 0
        fp_rows = fp_batches = clean_rows = 0
        corrupt_results: list[DetectionResult] = []
        secs = 0.0
        rows_timed = 0
        for b in clean_batches:
            bad, truth = inject(b, pt, RATE, rng, inj_ref)
            t0 = time.perf_counter()
            res = fn(bad, model)
            secs += time.perf_counter() - t0
            rows_timed += len(bad)
            corrupt_results.append(res)
            s = _score(res, truth.rows, level)
            if level == "batch":
                detected += s["detected"]
            else:
                tp += s["tp"]
                n_truth += s["n_truth"]
                flagged_corrupt += s["flagged"]
            clean_res = fn(b, model)
            clean_rows += len(b)
            fp_rows += len(clean_res.flagged_rows)
            fp_batches += bool(clean_res.batch_flag)
        raw_alert_rows = sum(len(fn(rb, model).flagged_rows) for rb in raw_batches)
        raw_rows = sum(len(rb) for rb in raw_batches)
        score, sample = _explain(corrupt_results)
        rows_per_sec = rows_timed / secs if secs else float("inf")
        entry: dict[str, Any] = {
            "level": level,
            "rows_per_sec": round(rows_per_sec),
            "cost_per_million_rows_usd": round(1e6 / rows_per_sec / 3600 * VCPU_USD_PER_HOUR, 6),
            "explainability_0_4": score,
            "sample_alert": sample[:240],
            "false_alarm_batches": f"{fp_batches}/{len(clean_batches)}",
        }
        if level == "batch":
            entry["detection_rate"] = round(detected / len(clean_batches), 3)
            entry["false_alarm_rate"] = round(fp_batches / len(clean_batches), 3)
        else:
            entry["detection_rate"] = round(tp / n_truth, 3) if n_truth else 0.0
            entry["precision_on_corrupted"] = round(tp / flagged_corrupt, 3) if flagged_corrupt else 0.0
            entry["false_alarm_rate"] = round(fp_rows / clean_rows, 5)
            entry["raw_data_alert_rate"] = round(raw_alert_rows / raw_rows, 5)
        out[pt] = entry
        logger.info("%s %s: %s", name, pt, {k: entry[k] for k in ("detection_rate", "false_alarm_rate")})
    return out


def evaluate_llm(
    clean_batches: list[pd.DataFrame], inj_ref: InjectionReference, client: GeminiClient | None,
) -> dict[str, Any]:
    """One corrupted sample per type + 2 clean samples, LLM_SAMPLE_ROWS rows each."""
    rng = np.random.default_rng(SEED)
    # Token estimate available even without a key (chars/4), clearly labelled as an estimate.
    probe = clean_batches[0]
    est_tokens_per_row = len(build_prompt(probe, list(range(LLM_SAMPLE_ROWS)))) / 4 / LLM_SAMPLE_ROWS + 700 / LLM_SAMPLE_ROWS
    est_cost = estimate_payg_cost(default_model(), int(est_tokens_per_row * 1e6), int(12 * 1e6))
    base = {"rows_per_call": LLM_SAMPLE_ROWS, "estimated_tokens_per_row": round(est_tokens_per_row, 1),
            "estimated_cost_per_million_rows_usd_payg_if_every_row_reviewed": round(est_cost, 2)}
    if client is None:
        return {**base, "status": "skipped_no_api_key"}

    per_type: dict[str, Any] = {}
    tokens_in: list[int] = []
    tokens_out: list[int] = []
    lat: list[float] = []
    try:
        fp_rows = clean_reviewed = 0
        fp_by_type: dict[str, int] = {pt: 0 for pt in PROBLEM_TYPES}
        for b in clean_batches[:2]:
            rows = sorted(rng.choice(len(b), LLM_SAMPLE_ROWS, replace=False).tolist())
            res, m = llm_review(b, rows, client)
            tokens_in.append(m.input_tokens); tokens_out.append(m.output_tokens); lat.append(m.latency_ms)
            clean_reviewed += len(rows)
            for pt, r in res.items():
                fp_by_type[pt] += len(r.flagged_rows) + (1 if r.batch_flag and not r.flagged_rows else 0)
            fp_rows += len(set().union(*[r.flagged_rows for r in res.values()]))
        for k, pt in enumerate(PROBLEM_TYPES):
            b = clean_batches[k % len(clean_batches)]
            bad, truth = inject(b, pt, RATE, rng, inj_ref)
            pos = sorted(truth.rows)[:6]
            others = [i for i in range(len(bad)) if i not in truth.rows]
            rows = sorted(set(pos) | set(rng.choice(others, LLM_SAMPLE_ROWS - len(pos), replace=False).tolist()))
            res, m = llm_review(bad, rows, client)
            tokens_in.append(m.input_tokens); tokens_out.append(m.output_tokens); lat.append(m.latency_ms)
            r = res[pt]
            entry: dict[str, Any] = {"explainability_0_4": _explain([r])[0], "sample_alert": _explain([r])[1][:240]}
            if PROBLEM_TYPES[pt]["level"] == "batch":
                entry["detected"] = bool(r.batch_flag)
            else:
                reviewed_truth = set(pos)
                entry["detection_rate_on_reviewed_rows"] = round(len(r.flagged_rows & reviewed_truth) / len(reviewed_truth), 3) if reviewed_truth else 0.0
                entry["wrong_rows_flagged"] = len(r.flagged_rows - reviewed_truth)
            entry["clean_sample_false_alarms"] = fp_by_type[pt]
            per_type[pt] = entry
    except QuotaExhaustedError as exc:
        return {**base, "status": "quota_exhausted", "reason": str(exc)[:200], "per_type": per_type}

    calls = len(tokens_in)
    tok_row_in = sum(tokens_in) / (calls * LLM_SAMPLE_ROWS)
    tok_row_out = sum(tokens_out) / (calls * LLM_SAMPLE_ROWS)
    return {
        **base,
        "status": "completed",
        "model": client.model,
        "calls": calls,
        "mean_latency_ms_per_call": round(statistics.mean(lat), 1),
        "rows_per_sec_sequential": round(LLM_SAMPLE_ROWS / (statistics.mean(lat) / 1000), 2),
        "measured_tokens_per_row_in": round(tok_row_in, 1),
        "measured_tokens_per_row_out": round(tok_row_out, 1),
        "cost_per_million_rows_usd_payg_if_every_row_reviewed": round(
            estimate_payg_cost(client.model, int(tok_row_in * 1e6), int(tok_row_out * 1e6)), 2),
        "clean_rows_reviewed": clean_reviewed,
        "clean_rows_falsely_flagged": fp_rows,
        "false_alarm_rate": round(fp_rows / clean_reviewed, 4),
        "per_type": per_type,
    }


def prepare() -> dict[str, Any]:
    raw = load_raw()
    pool, removed = clean_pool(raw)
    shuffled = pool.sample(frac=1.0, random_state=SEED).reset_index(drop=True)
    half = len(shuffled) // 2
    ref, ev = shuffled.iloc[:half].reset_index(drop=True), shuffled.iloc[half:].reset_index(drop=True)
    eval_batches = batches(ev, BATCH)[:N_EVAL_BATCHES]
    raw_typed = to_typed(raw)
    raw_batches = batches(raw_typed.sample(frac=1.0, random_state=SEED + 1).reset_index(drop=True), BATCH)[:N_EVAL_BATCHES]
    return {
        "raw": raw, "pool": pool, "removed": removed, "ref": ref, "eval_batches": eval_batches,
        "raw_batches": raw_batches, "rule_ref": RuleReference.from_frame(ref),
        "inj_ref": InjectionReference.from_frame(ref), "stats_model": StatsModel.fit(ref),
    }


def run_all_project_b(run_llm: bool = True) -> dict[str, Any]:
    ctx = prepare()
    client: GeminiClient | None = None
    if run_llm:
        try:
            client = GeminiClient(min_delay_sec=6.5)
        except MissingAPIKeyError as exc:
            logger.warning("LLM detector skipped: %s", exc)
    report: dict[str, Any] = {
        "protocol": {
            "raw_rows": len(ctx["raw"]), "clean_pool_rows": len(ctx["pool"]),
            "rows_removed_by_reason": ctx["removed"], "reference_rows": len(ctx["ref"]),
            "eval_batches": len(ctx["eval_batches"]), "batch_size": BATCH, "injection_rate": RATE,
            "seed": SEED, "vcpu_usd_per_hour_assumed": VCPU_USD_PER_HOUR,
        },
        "rules": evaluate_family("rules", RULES, ctx["rule_ref"], ctx["eval_batches"], ctx["raw_batches"], ctx["inj_ref"]),
        "stats": evaluate_family("stats", STATS, ctx["stats_model"], ctx["eval_batches"], ctx["raw_batches"], ctx["inj_ref"]),
        "llm": evaluate_llm(ctx["eval_batches"], ctx["inj_ref"], client),
    }
    from project_b.hybrid_pipeline.pipeline import evaluate_hybrid

    report["hybrid"] = evaluate_hybrid(ctx, client)
    if client:
        report["llm_usage_total"] = client.accumulator.summary()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "project_b_results.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    rep = run_all_project_b(run_llm=True)
    print(json.dumps(rep["protocol"], indent=2))
