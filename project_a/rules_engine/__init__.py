"""Deterministic rule-based Indian Income Tax Engine (Project A)."""

from project_a.rules_engine.calculator import TaxRulesEngine, calculate_tax
from project_a.rules_engine.models import (
    ClauseBreakdownItem,
    ParsedQueryResult,
    RegimeResult,
    TaxComparisonResult,
    TaxInput,
)

__all__ = [
    "ClauseBreakdownItem",
    "ParsedQueryResult",
    "RegimeResult",
    "TaxComparisonResult",
    "TaxInput",
    "TaxRulesEngine",
    "calculate_tax",
]
