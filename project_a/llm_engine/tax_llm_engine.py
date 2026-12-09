"""LLM-at-query-time tax engine using Gemini Free Tier.

Passes official statutory tax rule text in context for each request, instructs Gemini
to compute Old & New regime tax liabilities with clause-level breakdown in JSON,
validates the output via Pydantic, and records latency + token/cost telemetry.
"""

from __future__ import annotations

import json
import logging
from typing import Literal

from pydantic import BaseModel, Field

from common.gemini_client import GeminiClient, LLMCallMetrics
from project_a.data.official_rules import OFFICIAL_RULES_FY_2024_25, OFFICIAL_RULES_FY_2025_26
from project_a.rules_engine.models import TaxInput

logger = logging.getLogger(__name__)


class LLMRegimeBreakdown(BaseModel):
    taxable_income: int = Field(..., ge=0)
    hra_exemption: int = Field(0, ge=0)
    standard_deduction: int = Field(0, ge=0)
    other_deductions: int = Field(0, ge=0)
    slab_tax: int = Field(..., ge=0)
    rebate_87a: int = Field(0, ge=0)
    marginal_relief_87a: int = Field(0, ge=0)
    surcharge: int = Field(0, ge=0)
    cess: int = Field(..., ge=0)
    total_tax: int = Field(..., ge=0)
    clause_trace: list[str] = Field(default_factory=list)


class LLMCalculationOutput(BaseModel):
    old_regime: LLMRegimeBreakdown
    new_regime: LLMRegimeBreakdown
    recommended_regime: Literal["old", "new", "equal"]
    savings: int = Field(..., ge=0)
    explanation: str = ""


_SYSTEM_PROMPT = """You are an Indian Income Tax computation engine.
Compute the exact rupee tax liability under BOTH Old and New regimes strictly according to the provided official rules.
Do NOT apply Section 288B rounding to nearest Rs. 10; return rupee-exact integer tax values (with floor truncation on cess and slab tax matching the Income Tax Department calculator).

Return ONLY a valid JSON object matching this exact schema:
{
  "old_regime": {
    "taxable_income": int,
    "hra_exemption": int,
    "standard_deduction": int,
    "other_deductions": int,
    "slab_tax": int,
    "rebate_87a": int,
    "marginal_relief_87a": int,
    "surcharge": int,
    "cess": int,
    "total_tax": int,
    "clause_trace": ["Sec ...", "..."]
  },
  "new_regime": { ... same keys ... },
  "recommended_regime": "old" | "new" | "equal",
  "savings": int,
  "explanation": string
}"""


class TaxLLMEngine:
    """Computes Indian income tax by sending official rules + input to Gemini per query."""

    def __init__(self, client: GeminiClient | None = None) -> None:
        self.client = client or GeminiClient()

    def calculate(self, data: TaxInput) -> tuple[LLMCalculationOutput, LLMCallMetrics]:
        rules_text = (
            OFFICIAL_RULES_FY_2024_25
            if data.financial_year == "FY 2024-25"
            else OFFICIAL_RULES_FY_2025_26
        )
        prompt = (
            f"OFFICIAL STATUTORY RULES:\n{rules_text}\n\n"
            f"TAXPAYER STRUCTURED INPUT:\n{json.dumps(data.model_dump(), indent=2)}\n\n"
            "Compute Old and New regime tax step-by-step and output ONLY the JSON object."
        )
        raw, metrics = self.client.generate_json(
            prompt=prompt,
            system_instruction=_SYSTEM_PROMPT,
            temperature=0.0,
        )
        validated = LLMCalculationOutput.model_validate(raw)
        return validated, metrics
