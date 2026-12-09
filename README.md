# Rules vs LLMs: Fire AI take-home

Two systems, each built three ways and measured, then combined into the design I would ship.

- **Project A**: Indian income tax for salaried individuals (FY 2024-25, then the FY 2025-26 change):
  hand-coded rules vs LLM at query time vs LLM-compiled rules, plus a plain-language parser.
- **Project B**: data-quality layer for NYC 311 (2023): rules vs statistics/ML vs LLM review for 12
  problem types, plus a hybrid pipeline.

| Read this | For |
|---|---|
| [RESULTS_A.md](RESULTS_A.md) | comparison table, Task 5 change log, 100,000-user design |
| [RESULTS_B.md](RESULTS_B.md) | real issues in 2023 data, 12 x 3 detection/false-alarm/cost table, hybrid, scale design |
| [DECISION_MATRIX.md](DECISION_MATRIX.md) | every rule/stat/LLM/hybrid choice with its measurement |
| [AI_USAGE.md](AI_USAGE.md) | tools used and where the AI was wrong |

## Run it

Requires Python 3.10+ and Node.js 18+ (Node executes the Income Tax Department's own calculator script,
the reference oracle for Project A).

```bash
pip install -r requirements.txt
cp .env.example .env          # set GEMINI_API_KEY (free tier: https://aistudio.google.com/apikey)
python run_all.py             # tests + every benchmark + regenerates the RESULTS tables
python run_all.py --skip-llm  # no Gemini calls (~2 min); LLM columns show "n/a (no API key)"
pytest                        # tests only
```

The LLM is `gemini-3.5-flash-lite` (set in `.env`). Gemini 2.5 Flash is closed to new API users.
With a key, `run_all.py` makes roughly 200 Gemini calls, paced at one every 6.5 s for the free tier
(~25-30 minutes). Calls that hit a temporary 503 "high demand" error are retried with back-off. If the
daily quota runs out, the affected sections report `quota_exhausted` and everything else still completes.

Every number in the RESULTS / DECISION_MATRIX tables is written by `reporting/render.py` from
`results/*.json`, which `run_all.py` regenerates. Prose sits outside the generated blocks.

## Layout

```
common/gemini_client.py         Gemini wrapper: retries, token + latency accounting, pay-as-you-go cost
project_a/
  rules_engine/                 (a) hand-coded rules: TaxConfig per FY + calculator with clause trace
  llm_engine/                   (b) LLM at query time: statute text + input -> Gemini -> JSON
  hybrid_engine/                (c) LLM-compiled rules: compile once with Gemini, human-reviewed module
  parser/                       plain-language parser: Gemini extractor | regex, + shared validator
  data/                         250 structured cases, 50 + 20 plain-language cases, statute text,
                                verify_with_itd.py (checks every case against the official calculator)
  itd_reference/                itdcalc.js from incometax.gov.in + Node runner (the oracle)
  law_change/                   Task 5 experiment: stale / partial / updated, silent vs loud
  benchmarks/                   Task 4 measurements
  tests/
project_b/
  common.py                     data contract, 12 problem types, Alert model
  data/                         reproducible NYC 311 2023 sample (+ fetcher)
  profiling/                    Task 1 real-issue profile
  corruption_injector/          Task 2 seeded injector with ground truth
  rule_detectors/  statistical_detectors/  llm_detectors/   Task 3 families
  hybrid_pipeline/              Task 5 pipeline (routing table = decision matrix in code)
  benchmarks/                   Task 4 measurements + hybrid + inputs to scale projection
  tests/
integration_tests/              every Gemini code path exercised with a fake client (no key needed)
reporting/render.py             results/*.json -> markdown tables
run_all.py                      the one command
```

## Sample output (`python run_all.py`)

```
[1/6] pytest ...                       93 passed
[2/6] official ITD calculator check of every test case ...  250/250 rupee-exact
[3/6] Project A benchmarks ...
[4/6] NYC 311 2023 sample + raw profile ...
[5/6] Project B detectors + hybrid pipeline ...
[6/6] rendering RESULTS_A.md / RESULTS_B.md ...
{ "pytest_exit_code": 0, "project_a_llm": "completed", "project_b_llm": "completed" }
```

## Sources

Income Tax Department (incometax.gov.in) and the Finance Acts 2024 and 2025 for Project A, including the
e-Filing portal's tax-calculator script used as the reference calculator. NYC Open Data 311 Service
Requests (`erm2-nwe9`) for Project B. No other data sources.
