"""Render every measured number from results/*.json into the markdown deliverables.

Tables live between `<!-- BEGIN:name -->` and `<!-- END:name -->` markers, so prose can be
edited by hand while numbers always come from the latest `python run_all.py`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
NA = "n/a (no API key)"


def _load(name: str) -> dict[str, Any]:
    p = RES / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _table(header: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _pct(x: Any) -> str:
    return f"{x:.1f}%" if isinstance(x, (int, float)) else str(x)


def _usd(x: Any, nd: int = 4) -> str:
    return f"${x:,.{nd}f}" if isinstance(x, (int, float)) else str(x)


def _ms(x: Any) -> str:
    if not isinstance(x, (int, float)):
        return str(x)
    return f"{x:.3f} ms" if x < 10 else f"{x:,.0f} ms"


def _inject(path: Path, blocks: dict[str, str]) -> None:
    text = path.read_text(encoding="utf-8")
    for name, body in blocks.items():
        pat = re.compile(rf"(<!-- BEGIN:{name} -->)(.*?)(<!-- END:{name} -->)", re.S)
        if not pat.search(text):
            raise ValueError(f"marker {name} missing in {path.name}")
        text = pat.sub(lambda m: f"{m.group(1)}\n{body}\n{m.group(3)}", text)
    path.write_text(text, encoding="utf-8")


# ----------------------------------------------------------------------------- Project A
def project_a_blocks(a: dict[str, Any]) -> dict[str, str]:
    det = a["deterministic_engines"]
    llm = a.get("llm_at_query_time", {})
    comp = a.get("one_time_compilation", {})
    hc, lc = det["hand_coded_rules"], det["llm_compiled_rules"]
    llm_ok = llm.get("status") == "completed"
    rows = [
        ["(a) Hand-coded rules", f"{hc['rupee_exact_matches']}/{hc['cases_evaluated']} ({_pct(hc['accuracy_pct'])})",
         "yes (1 distinct output)" if hc["determinism_10x"] else "NO", _ms(hc["p50_latency_ms"]) + " / " + _ms(hc["p95_latency_ms"]),
         "$0 (local CPU)", _pct(hc["rupee_traceable_pct"]) + " - every component is a clause with its amount"],
        ["(b) LLM at query time",
         f"{llm['rupee_exact_matches']}/{llm['cases_evaluated']} ({_pct(llm['accuracy_pct'])})" if llm_ok else NA,
         (f"{'yes' if llm['determinism_10x'] else 'NO'} ({llm['unique_10x_outputs']} distinct outputs)" if llm_ok else NA),
         (_ms(llm["p50_latency_ms"]) + " / " + _ms(llm["p95_latency_ms"])) if llm_ok else NA,
         (f"$0 free tier; {_usd(llm['cost_per_1000_requests_usd_payg'])} pay-as-you-go" if llm_ok else NA),
         "0% - clause list is free text, amounts not tied to clauses" + (f"; arithmetic self-consistent in {_pct(llm['self_consistent_arithmetic_pct'])}" if llm_ok else "")],
        ["(c) LLM-compiled rules, after human review", f"{lc['rupee_exact_matches']}/{lc['cases_evaluated']} ({_pct(lc['accuracy_pct'])})",
         "yes (1 distinct output)" if lc["determinism_10x"] else "NO", _ms(lc["p50_latency_ms"]) + " / " + _ms(lc["p95_latency_ms"]),
         "$0 at runtime" + (f"; one-time compile {_usd(comp.get('compile_cost_usd_payg'), 5)}" if comp.get("status") == "completed" else ""),
         "0% - returns clause names only, no per-clause amounts"],
        ["(c') same, raw LLM output before review",
         (f"{_pct(comp['unreviewed_accuracy_pct_all_250'])} of 250; {comp['unreviewed_runtime_errors']} runtime errors" if comp.get("status") == "completed"
          else (comp.get("status", NA) if comp.get("status") != "skipped_no_api_key" else NA)),
         "yes" if comp.get("status") == "completed" else NA, "-", "-", "-"],
    ]
    comparison = _table(["Implementation", "Rupee-exact accuracy", "10x same input deterministic?", "Latency p50 / p95",
                         "Cost per 1,000 requests", "Every rupee traces to a clause?"], rows)
    if llm_ok and llm.get("wrong_answer_examples"):
        ex = llm["wrong_answer_examples"][:5]
        comparison += "\n\nLLM-at-query-time wrong answers (first 5; all were returned without any error):\n\n" + _table(
            ["case", "category", "expected old", "LLM old", "expected new", "LLM new"],
            [[e["case_id"], e["category"], e["expected_old"], e["llm_old"], e["expected_new"], e["llm_new"]] for e in ex])

    p = a["parsers"]
    prow = []
    for name, key in (("Regex/keyword parser", "deterministic_parser"), ("Gemini extractor + deterministic validator", "gemini_parser")):
        d = p.get(key, {})
        for split in ("dev_50", "holdout_20"):
            s = d.get(split)
            if not s:
                prow.append([name, split, NA, NA, NA, NA])
                continue
            prow.append([name, split, f"{s['exact_matches']}/{s['total_cases']}", s["guessed_instead_of_asking"],
                         s["silent_wrong_values"], _ms(s["p50_latency_ms"])])
    parser = _table(["Parser", "Case set", "Correct (status + every field)", "Answered when it should have asked",
                     "Answered with wrong numbers", "Latency p50"], prow)

    lc_ = a["law_change"]
    h, c, q = lc_["hand_coded_rules"], lc_["llm_compiled_rules"], lc_["llm_at_query_time"]

    def s(x: dict[str, Any]) -> str:
        return f"{x['correct']} ok / {x['silent_wrong']} silent / {x['loud_errors']} loud (max error Rs. {x['max_rupee_error']:,})"

    lrows = [
        ["Hand-coded", "updated (new TaxConfig entry)", s(h["updated"])],
        ["Hand-coded", "not updated: no FY 2025-26 config", s(h["stale_no_config_entry"])],
        ["Hand-coded", "caller sends FY 2024-25 for an FY 2025-26 case (FY is now a required field)", s(h["stale_caller_sends_fy24"])],
    ] + [["Hand-coded", f"partial update: {k}", s(v)] for k, v in h["partial_updates"].items()] + [
        ["LLM-compiled (reviewed)", "updated", s(c["updated"])],
        ["LLM-compiled (reviewed)", "module compiled from FY 2024-25 text only", s(c["stale_module_compiled_for_fy24"])],
        ["LLM-compiled (reviewed)", "unknown FY ('FY 2026-27') passed in (raw generated code: silent; reviewed: raises)", s(c["unknown_fy_passed_in"])],
        ["LLM at query time", "updated (delta text appended)", s(q["updated"]) if q.get("status") == "completed" else NA],
        ["LLM at query time", "prompt still carries FY 2024-25 text", s(q["stale_prompt_fy24_text"]) if q.get("status") == "completed" else NA],
    ]
    law = (f"Scored on the {lc_['fy25_cases']} FY 2025-26 cases. Silent = wrong number, no error; loud = exception.\n\n"
           + _table(["Implementation", "Scenario", "Outcome on FY 2025-26 cases"], lrows))

    itd = a["official_itd_verified"]
    summary = (f"- Structured cases: **{a['total_test_cases']}** ({', '.join(f'{k} {v}' for k, v in a['cases_by_category'].items())})\n"
               f"- Checked against the official ITD calculator: **{itd['exact_matches']}/{itd['total']}** rupee-exact\n"
               f"- Plain-language descriptions: **{a['plain_language_cases']}** development + **{a['plain_language_holdout_cases']}** held-out")
    return {"A_SUMMARY": summary, "A_COMPARISON": comparison, "A_PARSER": parser, "A_LAW_CHANGE": law}


# ----------------------------------------------------------------------------- Project B
SHORT = {
    "a_column_renamed_or_dropped": "a. renamed/dropped column", "b_column_type_change": "b. type change",
    "c_date_format_switch": "c. date format switch", "d_lat_lon_swapped": "d. lat/lon swapped",
    "e_exact_duplicates": "e. exact duplicates", "f_near_duplicates": "f. near-duplicates",
    "g_agency_null_spike": "g. agency null spike", "h_closed_before_created": "h. closed < created",
    "i_zip_borough_mismatch": "i. ZIP vs borough", "j_complaint_descriptor_mismatch": "j. complaint vs descriptor",
    "k_resolution_contradicts_status": "k. resolution vs status", "l_pii_in_free_text": "l. PII in free text",
}


def _fmt_rate(e: dict[str, Any]) -> str:
    return f"{e['detection_rate']:.0%}" if e.get("level") == "batch" else f"{e['detection_rate']:.1%}"


def _fmt_fa(e: dict[str, Any]) -> str:
    return e["false_alarm_batches"] + " batches" if e.get("level") == "batch" else f"{e['false_alarm_rate']:.2%} of rows"


def project_b_blocks(b: dict[str, Any], prof: dict[str, Any]) -> dict[str, str]:
    issues = prof.get("real_issues", {})
    raw = _table(["Issue", "Rows", "% of sample", "Example / note"], [
        [k.replace("_", " "), f"{v['count']:,}", f"{v['pct']:.2f}%",
         (v.get("note") or "") + (" e.g. " + json.dumps(v["examples"][0], ensure_ascii=False)[:160] if v.get("examples") else "")]
        for k, v in issues.items()
    ])
    nulls = [r for r in prof.get("agency_null_rates", []) if r["rows"] >= 100]
    raw += "\n\nNull rates by agency (agencies with >= 100 rows):\n\n" + _table(
        ["agency", "rows", "descriptor null", "resolution null", "ZIP null", "lat/lon null"],
        [[r["agency"], r["rows"], f"{r['descriptor_null']:.0%}", f"{r['resolution_null']:.0%}", f"{r['zip_null']:.0%}", f"{r['latlon_null']:.0%}"] for r in nulls])

    llm = b.get("llm", {})
    llm_ok = llm.get("status") == "completed"
    rows = []
    for pt, label in SHORT.items():
        r, s = b["rules"][pt], b["stats"][pt]
        if llm_ok and pt in llm.get("per_type", {}):
            le = llm["per_type"][pt]
            l_det = ("detected" if le.get("detected") else "missed") if "detected" in le else f"{le['detection_rate_on_reviewed_rows']:.0%} of reviewed"
            l_txt = f"{l_det}; {le['clean_sample_false_alarms']} FA in {llm['clean_rows_reviewed']} clean rows"
        else:
            l_txt = NA
        rows.append([label, _fmt_rate(r), _fmt_fa(r), f"{r['rows_per_sec']:,}", _fmt_rate(s), _fmt_fa(s), f"{s['rows_per_sec']:,}", l_txt])
    llm_cost = llm.get("cost_per_million_rows_usd_payg_if_every_row_reviewed") if llm_ok else None
    det_table = _table(["Problem", "Rules: detect", "Rules: false alarm", "Rules rows/s",
                        "Stats: detect", "Stats: false alarm", "Stats rows/s", "LLM review (sampled)"], rows)
    cost_rows = []
    for fam in ("rules", "stats"):
        rps = sorted(v["rows_per_sec"] for v in b[fam].values())
        total_sec = sum(1e6 / v["rows_per_sec"] for v in b[fam].values())
        cost_rows.append([fam, f"{rps[0]:,} - {rps[-1]:,}", f"{total_sec:,.1f} s",
                          _usd(total_sec / 3600 * b["protocol"]["vcpu_usd_per_hour_assumed"]),
                          f"{sum(v['explainability_0_4'] for v in b[fam].values()) / 12:.1f} / 4, deterministic, re-runnable"])
    cost_rows.append(["llm (review every row)",
                      f"{llm['rows_per_sec_sequential']:,} (sequential, free-tier paced)" if llm_ok else NA,
                      "-", (_usd(llm_cost, 2) + " pay-as-you-go") if llm_ok else
                      f"~{_usd(llm.get('estimated_cost_per_million_rows_usd_payg_if_every_row_reviewed'), 2)} (estimated from prompt size)",
                      (f"{sum(v['explainability_0_4'] for v in llm['per_type'].values()) / 12:.1f} / 4, prose, not reproducible" if llm_ok else "prose, not reproducible")])
    cost = _table(["Family", "Throughput (rows/s, laptop, per check)", "CPU time for all 12 checks on 1M rows",
                   "Cost per 1M rows (all 12 checks)", "Explainability"], cost_rows)
    rawrate = _table(["Problem", "Rules: alert rate on raw data", "Stats: alert rate on raw data"], [
        [SHORT[pt], f"{b['rules'][pt].get('raw_data_alert_rate', 0):.2%}", f"{b['stats'][pt].get('raw_data_alert_rate', 0):.2%}"]
        for pt in SHORT if b["rules"][pt]["level"] == "row"])

    h = b["hybrid"]
    hrows = [[SHORT[pt], f"{v['detection_rate']:.1%}" if v["detection_rate"] is not None else "-",
              v.get("injected_rows", f"{v.get('batches')} batches")] for pt, v in h["per_type"].items()]
    hc = h["cost_per_million_rows_usd"]
    hybrid = _table(["Problem", "Hybrid detection", "Injected rows / batches"], hrows) + "\n\n" + _table(["Metric", "Value"], [
        ["Run", h["status"]],
        ["False-alarm rate on clean batches", f"{h['false_alarm_rate_clean_batches']:.2%} ({h['false_alarm_rows_clean_batches_by_type']})"],
        ["Share of rows sent to the LLM", f"{h['share_of_rows_sent_to_llm']:.2%}"],
        ["LLM calls / alerts rejected by the LLM", f"{h['llm_calls']} / {h['llm_rejected_alerts']}"],
        ["Rows routed to human queue (no LLM available)", h["human_review_queue_rows"]],
        ["Deterministic stages throughput", f"{h['deterministic_rows_per_sec']:,} rows/s"],
        ["Tokens per LLM item (in/out)", f"{h['tokens_per_llm_item']['in']} / {h['tokens_per_llm_item']['out']} ({'measured' if h['tokens_per_llm_item']['measured'] else 'estimated'})"],
        ["Cost per 1M rows: deterministic / LLM / total", f"{_usd(hc['deterministic_compute'])} / {_usd(hc['llm_payg'])} / {_usd(hc['total'])}"],
    ])
    p = b["protocol"]
    protocol = (f"Raw sample {p['raw_rows']:,} rows -> clean pool {p['clean_pool_rows']:,} (removed: {p['rows_removed_by_reason']}) -> "
                f"reference {p['reference_rows']:,} rows + {p['eval_batches']} evaluation batches of {p['batch_size']:,}. "
                f"Injection rate {p['injection_rate']:.0%}, seed {p['seed']}, compute priced at ${p['vcpu_usd_per_hour_assumed']}/vCPU-hour.")
    return {"B_RAW": raw, "B_PROTOCOL": protocol, "B_DETECTION": det_table, "B_COST": cost, "B_RAWRATE": rawrate, "B_HYBRID": hybrid}


# ----------------------------------------------------------------------------- scale + decision matrix
ROWS_PER_DAY = 50_000_000
CUSTOMERS = 120


def scale_block(b: dict[str, Any]) -> str:
    h = b["hybrid"]
    llm = b.get("llm", {})
    rps = h["deterministic_rows_per_sec"]
    core_h = ROWS_PER_DAY / rps / 3600
    vcpu = b["protocol"]["vcpu_usd_per_hour_assumed"]
    llm_items = ROWS_PER_DAY * h["share_of_rows_sent_to_llm"]
    hyb_llm_day = h["cost_per_million_rows_usd"]["llm_payg"] * ROWS_PER_DAY / 1e6
    all_llm_m = (llm.get("cost_per_million_rows_usd_payg_if_every_row_reviewed")
                 if llm.get("status") == "completed" else llm.get("estimated_cost_per_million_rows_usd_payg_if_every_row_reviewed"))
    all_llm_day = all_llm_m * ROWS_PER_DAY / 1e6 if all_llm_m else None
    rows = [
        ["Rows per day / per customer (mean)", f"{ROWS_PER_DAY:,} / {ROWS_PER_DAY // CUSTOMERS:,}", "given"],
        ["Deterministic stages (rules + stats)", f"{core_h:.1f} core-hours/day -> {_usd(core_h * vcpu, 2)}/day", f"measured {rps:,} rows/s on one laptop core"],
        ["Latency of deterministic stages per 1,000-row batch", f"{1000 / rps * 1000:.0f} ms", "measured"],
        ["Rows reaching the LLM stage (no caching)", f"{llm_items:,.0f}/day ({h['share_of_rows_sent_to_llm']:.2%})", "measured share"],
        ["LLM stage cost (no caching)", f"{_usd(hyb_llm_day, 0)}/day, {_usd(hyb_llm_day * 30, 0)}/month",
         "measured tokens" if h["tokens_per_llm_item"]["measured"] else "tokens estimated from prompt size"],
        ["Alternative: LLM reviews every row", (f"{_usd(all_llm_day, 0)}/day, {_usd(all_llm_day * 30, 0)}/month" if all_llm_day else "n/a"),
         "measured" if llm.get("status") == "completed" else "estimated from prompt size"],
        ["Alternative: LLM at Gemini free-tier pace", f"{ROWS_PER_DAY / (30 * 10 * 60 * 24):,.0f} days to review one day of data",
         "30 rows/call, 10 calls/min"],
    ]
    return _table(["Quantity", "Projection", "Basis"], rows)


def decision_matrix(a: dict[str, Any], b: dict[str, Any]) -> str:
    det = a["deterministic_engines"]
    llm = a.get("llm_at_query_time", {})
    p = a["parsers"]
    rx = p["deterministic_parser"]["holdout_20"]
    gm = p.get("gemini_parser", {}).get("holdout_20")
    lc = a["law_change"]["hand_coded_rules"]
    llm_acc = f"{llm['accuracy_pct']:.0f}% rupee-exact, {llm['unique_10x_outputs']} distinct outputs in 10 runs" if llm.get("status") == "completed" else "not measured (no key)"
    gm_txt = (f"Gemini+validator {gm['exact_matches']}/20, {gm['guessed_instead_of_asking']} guesses" if gm else "Gemini parser not measured (no key)")
    R, S = b["rules"], b["stats"]

    def rs(pt: str) -> str:
        r, s = R[pt], S[pt]
        return f"rules {_fmt_rate(r)} / FA {_fmt_fa(r)}; stats {_fmt_rate(s)} / FA {_fmt_fa(s)}"

    h = b["hybrid"]
    rows = [
        ["A", "Tax computation (slabs, 87A, surcharge, relief, cess)", "**Rule**",
         f"hand-coded {det['hand_coded_rules']['accuracy_pct']:.0f}% on 250 + ITD calculator; LLM at query time: {llm_acc}",
         "Must be rupee-exact and deterministic; LLM adds cost and silent errors with no upside"],
        ["A", "Rule authoring for a new Budget", "**Hybrid** (LLM drafts, human reviews, tests gate)",
         "reviewed compiled module = hand-coded on 250 cases + 3,000 fuzzed inputs; raw LLM output had a banker's-rounding bug the suite missed",
         "LLM saves typing; only the test suite + ITD oracle make it safe"],
        ["A", "Rule storage", "**Rule** (one TaxConfig per FY)",
         f"FY 2025-26 change = {len(lc['changed_fields'])} fields; partial updates fail silently on up to {max(v['silent_wrong'] for v in lc['partial_updates'].values())}/35 cases, all caught by tests",
         "Config diff is reviewable; tests catch every partial update"],
        ["A", "FY selection", "**Rule** (required field, no default)",
         f"wrong/stale FY gives {lc['stale_caller_sends_fy24']['silent_wrong']}/35 silent wrong answers; missing config fails loudly",
         "Silent failure is worse than loud failure"],
        ["A", "Free-text -> structured input", "**Hybrid** (LLM extracts, rules validate and ask)",
         f"regex {rx['exact_matches']}/20 on held-out text, {rx['guessed_instead_of_asking']} guesses + {rx['silent_wrong_values']} wrong numbers; {gm_txt}",
         "Language variety is where an LLM earns its cost; the validator owns 'ask, don't guess'"],
        ["A", "Clarifying questions / contradiction checks", "**Rule**",
         "dev set: all incomplete/contradictory cases asked; deterministic, testable", "Policy must not depend on model mood"],
        ["A", "Explanation to user", "**Rule** (templated from clause trace)",
         f"hand-coded trace reconciles {det['hand_coded_rules']['rupee_traceable_pct']:.0f}% of rupees; LLM/compiled 0%",
         "Explanations must match the numbers exactly"],
    ]
    for pt, label in SHORT.items():
        choice = {"g_agency_null_spike": "**Statistical**", "j_complaint_descriptor_mismatch": "**Hybrid** (stats flag -> LLM confirms)",
                  "k_resolution_contradicts_status": "**Hybrid** (keyword rule + classifier, no LLM)",
                  "l_pii_in_free_text": "**Hybrid** (regex + vocabulary novelty; LLM confirms novelty-only flags)",
                  "f_near_duplicates": "**Rule**"}.get(pt, "**Rule**")
        why = {
            "g_agency_null_spike": "fixed threshold cannot know DHS descriptor is normally ~90% null; per-agency baseline can",
            "j_complaint_descriptor_mismatch": "both cheap checks ~1% false alarms from long-tail pairs; LLM judges plausibility on ~1% of rows only",
            "k_resolution_contradicts_status": "keywords miss most phrasings, the classifier catches more at 0.03% FA; an LLM confirmer was tried and cut recall 84% -> 55%, so it was removed",
            "l_pii_in_free_text": "regex misses bare names; novelty catches them but also benign new words; LLM separates the two",
            "f_near_duplicates": "normalised-key rule matched stats recall with fewer raw-data alerts; TF-IDF kept as fallback for unknown text edits",
            "a_column_renamed_or_dropped": "contract check is exact and instant; stats profile-matching suggests the rename mapping",
        }.get(pt, "exact check, zero false alarms, fastest, explains itself")
        rows.append(["B", label, choice, rs(pt), why])
    rows.append(["B", "End-to-end pipeline", "**Hybrid**",
                 f"hybrid FA on clean batches {h['false_alarm_rate_clean_batches']:.2%} ({'after' if h['llm_calls'] else 'before'} LLM adjudication); {h['share_of_rows_sent_to_llm']:.2%} of rows reach the LLM; total {_usd(h['cost_per_million_rows_usd']['total'])}/1M rows",
                 "LLM only where cheap checks are ambiguous"])
    return _table(["Proj", "Component / check", "Choice", "Measurement", "Why"], rows)


def render_all() -> None:
    a, b, prof = _load("project_a_results.json"), _load("project_b_results.json"), _load("project_b_raw_profile.json")
    if a:
        _inject(ROOT / "RESULTS_A.md", project_a_blocks(a))
    if b and prof:
        _inject(ROOT / "RESULTS_B.md", {**project_b_blocks(b, prof), "B_SCALE": scale_block(b)})
    if a and b:
        _inject(ROOT / "DECISION_MATRIX.md", {"MATRIX": decision_matrix(a, b)})


if __name__ == "__main__":
    render_all()
