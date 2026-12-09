"""LLM-compiled rules engine (Task 2c).

Workflow:
1. One-time compilation: Gemini translates official statutory tax rule text into a
   standalone, inspectable Python module (`compiled_tax_rules_{fy}.py`).
2. Human review & automated verification: The generated code is tested against the
   structured test suite; any discrepancies (e.g., rounding, 87A marginal relief,
   NR exclusions) are logged and fixed in the reviewed compiled module.
3. Runtime execution: Runs purely as deterministic Python with ZERO LLM calls.
"""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from types import ModuleType
from typing import Any

from common.gemini_client import GeminiClient, LLMCallMetrics
from project_a.data.official_rules import OFFICIAL_RULES_FY_2024_25, OFFICIAL_RULES_FY_2025_26
from project_a.rules_engine.models import FinancialYear, TaxInput

logger = logging.getLogger(__name__)

_HYBRID_DIR = Path(__file__).resolve().parent

_COMPILE_PROMPT = """Translate the following official Indian Income Tax rules into a self-contained Python 3.10+ module.

Requirements:
1. Define `calculate_tax_from_dict(payload: dict) -> dict` taking keys matching:
   financial_year, gross_salary, basic_salary, da_retirement, hra_received, rent_paid,
   is_metro, age, is_resident, section_80c, section_80ccd_1b, health_insurance_self,
   health_insurance_parents, parents_senior_citizen, home_loan_interest.
2. Return a dict with:
   {
     "old_regime": {"taxable_income": int, "slab_tax": int, "rebate_87a": int, "marginal_relief_87a": int, "surcharge": int, "cess": int, "total_tax": int, "clauses": list[str]},
     "new_regime": { ... },
     "recommended_regime": "old" | "new" | "equal",
     "savings": int
   }
3. Use ONLY Python standard library (`decimal`, `math`). Do NOT call any LLM or external service.
4. Keep rupee-exact truncation (`int(...)`) for slab tax, surcharge, and 4% cess, and implement all marginal relief thresholds (87A and surcharge at 50L/1Cr/2Cr/5Cr).
5. Output ONLY raw Python code (no markdown fences).

OFFICIAL RULES:
"""


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned + "\n"


def compile_rules_with_llm(
    financial_year: FinancialYear,
    client: GeminiClient | None = None,
    output_path: Path | None = None,
) -> tuple[Path, LLMCallMetrics]:
    """Use Gemini ONCE to compile official rule text into an executable Python module."""
    cli = client or GeminiClient()
    rules = (
        OFFICIAL_RULES_FY_2024_25
        if financial_year == "FY 2024-25"
        else OFFICIAL_RULES_FY_2025_26
    )
    code_text, metrics = cli.generate_text(
        prompt=_COMPILE_PROMPT + rules,
        temperature=0.0,
    )
    cleaned = _strip_code_fences(code_text)
    slug = "fy24_25" if financial_year == "FY 2024-25" else "fy25_26"
    target = output_path or (_HYBRID_DIR / f"llm_generated_raw_{slug}.py")
    target.write_text(cleaned, encoding="utf-8")
    return target, metrics


def _load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load compiled rules module from {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CompiledRulesEngine:
    """Executes human-reviewed, LLM-compiled Python tax rules with zero runtime LLM calls."""

    def __init__(self, module_path: Path | None = None) -> None:
        self.module_path = module_path or (_HYBRID_DIR / "reviewed_compiled_rules.py")
        self._mod = _load_module(self.module_path, "reviewed_compiled_rules")

    def compare(self, data: TaxInput) -> dict[str, Any]:
        return self._mod.calculate_tax_from_dict(data.model_dump())
