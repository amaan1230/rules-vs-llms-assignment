"""Shared Gemini Free Tier client with token, latency, and cost tracking."""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

# Load .env from repo root if present
_REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_REPO_ROOT / ".env")

# Reference pay-as-you-go pricing (USD per 1M input, output tokens)
# Used strictly for projected commercial cost comparisons alongside Free Tier ($0).
MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    # Paid-tier Standard list prices from https://aistudio.google.com/docs/pricing (checked 2026-12-09).
    # Output price includes thinking tokens.
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    # No longer on the pricing page; kept only as the fallback for unlisted models.
    "gemini-2.5-flash": (0.15, 0.60),
}


class MissingAPIKeyError(RuntimeError):
    """Raised when GEMINI_API_KEY is missing or still set to a placeholder."""


class QuotaExhaustedError(RuntimeError):
    """Raised when the Gemini API free-tier quota/rate limit cannot be recovered."""


@dataclass
class LLMCallMetrics:
    """Telemetry captured for a single Gemini API call."""

    model: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    total_tokens: int
    free_tier_cost_usd: float = 0.0
    projected_payg_cost_usd: float = 0.0


@dataclass
class LLMUsageAccumulator:
    """Aggregates token and latency metrics across multiple Gemini calls."""

    calls: list[LLMCallMetrics] = field(default_factory=list)

    def add(self, metrics: LLMCallMetrics) -> None:
        self.calls.append(metrics)

    @property
    def total_calls(self) -> int:
        return len(self.calls)

    @property
    def total_input_tokens(self) -> int:
        return sum(c.input_tokens for c in self.calls)

    @property
    def total_output_tokens(self) -> int:
        return sum(c.output_tokens for c in self.calls)

    @property
    def total_latency_ms(self) -> float:
        return sum(c.latency_ms for c in self.calls)

    @property
    def total_payg_cost_usd(self) -> float:
        return sum(c.projected_payg_cost_usd for c in self.calls)

    def summary(self) -> dict[str, Any]:
        n = len(self.calls)
        return {
            "total_calls": n,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "avg_latency_ms": round(self.total_latency_ms / n, 2) if n else 0.0,
            "free_tier_cost_usd": 0.0,
            "projected_payg_cost_usd": round(self.total_payg_cost_usd, 6),
        }


DEFAULT_MODEL = "gemini-3.5-flash-lite"


def default_model() -> str:
    """Model used for every Gemini call and every cost projection (override with GEMINI_MODEL)."""
    return os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def model_price(model: str) -> tuple[float, float]:
    """USD per 1M (input, output) tokens.

    GEMINI_PRICE_IN_PER_1M / GEMINI_PRICE_OUT_PER_1M in .env take precedence, so the list price
    from ai.google.dev/pricing can be set without touching code. Unknown models fall back to the
    Gemini 2.5 Flash price with a warning, never silently.
    """
    env_in = os.environ.get("GEMINI_PRICE_IN_PER_1M", "").strip()
    env_out = os.environ.get("GEMINI_PRICE_OUT_PER_1M", "").strip()
    if env_in and env_out:
        return float(env_in), float(env_out)
    if model in MODEL_PRICING_USD_PER_1M:
        return MODEL_PRICING_USD_PER_1M[model]
    logger.warning("No price configured for %s; using Gemini 2.5 Flash price. Set GEMINI_PRICE_IN_PER_1M/OUT in .env.", model)
    return MODEL_PRICING_USD_PER_1M["gemini-2.5-flash"]


def estimate_payg_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate USD cost under standard pay-as-you-go pricing for comparison."""
    in_rate, out_rate = model_price(model)
    return (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate


class GeminiClient:
    """Thin, auditable wrapper over google-genai with retry & token tracking."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        max_retries: int = 4,
        min_delay_sec: float = 0.0,
    ) -> None:
        resolved_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not resolved_key or resolved_key.strip() in {"", "your_gemini_api_key_here"}:
            raise MissingAPIKeyError(
                "GEMINI_API_KEY is not configured. Set it in .env or environment variables."
            )
        self.model = model or default_model()
        self.max_retries = max_retries
        self.min_delay_sec = min_delay_sec
        self._client = genai.Client(api_key=resolved_key.strip())
        self.accumulator = LLMUsageAccumulator()

    def generate_json(
        self,
        prompt: str,
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> tuple[dict[str, Any], LLMCallMetrics]:
        """Call Gemini expecting a JSON object and return parsed dict + call telemetry."""
        text, metrics = self._generate_raw(
            prompt=prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            response_mime_type="application/json",
        )
        cleaned = text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
        parsed = json.loads(cleaned)
        return parsed, metrics

    def generate_text(
        self,
        prompt: str,
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> tuple[str, LLMCallMetrics]:
        """Call Gemini for plain text or code output and return text + call telemetry."""
        return self._generate_raw(
            prompt=prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            response_mime_type=None,
        )

    def _generate_raw(
        self,
        prompt: str,
        system_instruction: str | None,
        temperature: float,
        response_mime_type: str | None,
    ) -> tuple[str, LLMCallMetrics]:
        config_kwargs: dict[str, Any] = {
            "temperature": temperature,
            # we never pass tools; disabling AFC also silences the SDK's AFC warning
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        if response_mime_type:
            config_kwargs["response_mime_type"] = response_mime_type
        config = types.GenerateContentConfig(**config_kwargs)

        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            if self.min_delay_sec > 0:
                time.sleep(self.min_delay_sec)
            start = time.perf_counter()
            try:
                response = self._client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=config,
                )
                latency_ms = (time.perf_counter() - start) * 1000.0
                usage = getattr(response, "usage_metadata", None)
                in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
                out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
                tot_tok = int(getattr(usage, "total_token_count", in_tok + out_tok) or (in_tok + out_tok))
                metrics = LLMCallMetrics(
                    model=self.model,
                    latency_ms=round(latency_ms, 2),
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    total_tokens=tot_tok,
                    free_tier_cost_usd=0.0,
                    projected_payg_cost_usd=estimate_payg_cost(self.model, in_tok, out_tok),
                )
                self.accumulator.add(metrics)
                return (response.text or ""), metrics
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                is_rate_limit = "429" in msg or "resource_exhausted" in msg or "quota" in msg
                # 500/503 = server overloaded ("This model is currently experiencing high demand"):
                # transient, so retry instead of scoring it as a wrong answer.
                is_overloaded = "503" in msg or "unavailable" in msg or "500" in msg or "overloaded" in msg
                if (is_rate_limit or is_overloaded) and attempt < self.max_retries:
                    backoff = 5.0 * 2 ** (attempt - 1)
                    logger.warning("Gemini %s on attempt %d/%d; retrying in %.0fs",
                                   "rate limit" if is_rate_limit else "overload", attempt, self.max_retries, backoff)
                    time.sleep(backoff)
                    continue
                if is_rate_limit:
                    raise QuotaExhaustedError(f"Gemini quota exhausted after {attempt} attempts: {exc}") from exc
                raise

        raise QuotaExhaustedError(f"Gemini call failed: {last_exc}")
