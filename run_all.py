"""One command that reproduces every number in RESULTS_A.md, RESULTS_B.md and DECISION_MATRIX.md.

    python run_all.py              # tests + all benchmarks (LLM parts run if GEMINI_API_KEY is set)
    python run_all.py --skip-llm   # deterministic parts only (no Gemini calls)
    python run_all.py --skip-tests

Steps: pytest -> official ITD calculator check of all 250 cases -> Project A benchmarks ->
NYC 311 download (if missing) + raw profile -> Project B benchmarks + hybrid -> render reports.
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-llm", action="store_true", help="do not call Gemini")
    ap.add_argument("--skip-tests", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    t0 = time.time()
    status: dict[str, object] = {}

    if not args.skip_tests:
        print("[1/6] pytest ...", flush=True)
        rc = subprocess.call([sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:warnings"], cwd=ROOT)
        status["pytest_exit_code"] = rc
        if rc != 0:
            print("Tests failed; continuing so the benchmarks still report numbers.", flush=True)

    print("[2/6] official ITD calculator check of every test case ...", flush=True)
    from project_a.data.verify_with_itd import verify_all

    snap = verify_all(write=True)
    print(f"      {snap['exact_matches']}/{snap['total_verified']} rupee-exact", flush=True)

    print("[3/6] Project A benchmarks ...", flush=True)
    from project_a.benchmarks.run_benchmarks import run_all_project_a

    a = run_all_project_a(run_llm=not args.skip_llm)
    status["project_a_llm"] = a["llm_at_query_time"].get("status")

    print("[4/6] NYC 311 2023 sample + raw profile ...", flush=True)
    from project_b.data.fetch_nyc311 import fetch_nyc311_2023
    from project_b.profiling.profiler import profile_nyc311_raw

    fetch_nyc311_2023()
    profile_nyc311_raw()

    print("[5/6] Project B detectors + hybrid pipeline ...", flush=True)
    from project_b.benchmarks.run_benchmarks import run_all_project_b

    b = run_all_project_b(run_llm=not args.skip_llm)
    status["project_b_llm"] = b["llm"].get("status")

    print("[6/6] rendering RESULTS_A.md / RESULTS_B.md ...", flush=True)
    from reporting.render import render_all

    render_all()
    status["seconds"] = round(time.time() - t0, 1)
    (ROOT / "results" / "run_status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    print(json.dumps(status, indent=2))
    return 0 if status.get("pytest_exit_code", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
