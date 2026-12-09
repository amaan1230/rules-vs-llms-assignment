"""Pydantic data models for the Indian Income Tax Engine (Project A)."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, model_validator


FinancialYear = Literal["FY 2024-25", "FY 2025-26"]
RegimeName = Literal["old", "new"]


class TaxInput(BaseModel):
    """Structured salaried taxpayer profile (salary income head only)."""

    # Required on purpose: a default FY turned a stale-year mistake into silent wrong tax (Task 5).
    financial_year: FinancialYear
    gross_salary: int = Field(..., ge=0, description="Total annual gross salary in INR")
    basic_salary: int = Field(0, ge=0, description="Annual basic salary in INR (used for HRA)")
    da_retirement: int = Field(0, ge=0, description="DA forming part of retirement benefits in INR")
    hra_received: int = Field(0, ge=0, description="Annual HRA component received in INR")
    rent_paid: int = Field(0, ge=0, description="Annual house rent paid in INR")
    is_metro: bool = Field(False, description="True if residence is Delhi, Mumbai, Kolkata, or Chennai")
    age: int = Field(30, ge=0, le=120, description="Taxpayer age in years during the FY")
    is_resident: bool = Field(True, description="True if Resident Individual under Income-tax Act")
    section_80c: int = Field(0, ge=0, description="Eligible Section 80C investments/payments in INR")
    section_80ccd_1b: int = Field(0, ge=0, description="Additional Tier-1 NPS contribution u/s 80CCD(1B)")
    health_insurance_self: int = Field(0, ge=0, description="Section 80D premium for self/spouse/children")
    health_insurance_parents: int = Field(0, ge=0, description="Section 80D premium for parents")
    parents_senior_citizen: bool = Field(False, description="True if either parent is >= 60 years old")
    home_loan_interest: int = Field(0, ge=0, description="Self-occupied house property loan interest u/s 24(b)")

    @model_validator(mode="after")
    def _validate_salary_components(self) -> "TaxInput":
        if self.basic_salary + self.da_retirement > self.gross_salary and self.gross_salary > 0:
            raise ValueError("basic_salary + da_retirement cannot exceed gross_salary")
        if self.hra_received > self.gross_salary and self.gross_salary > 0:
            raise ValueError("hra_received cannot exceed gross_salary")
        return self


class ClauseBreakdownItem(BaseModel):
    """Single traceable statutory step contributing to tax computation."""

    clause_id: str
    description: str
    amount: int
    formula: str


class RegimeResult(BaseModel):
    """Complete rupee-exact tax computation for one tax regime."""

    regime: RegimeName
    gross_salary: int
    hra_exemption: int
    standard_deduction: int
    home_loan_interest_deduction: int
    chapter_via_deductions: int
    taxable_income_exact: int
    taxable_income: int
    slab_tax: int
    rebate_87a: int
    marginal_relief_87a: int
    tax_after_rebate: int
    surcharge_before_relief: int
    surcharge_marginal_relief: int
    surcharge: int
    cess: int
    total_tax: int
    total_tax_288b: int  # Statutory Sec 288B rounded to nearest Rs. 10
    clauses: list[ClauseBreakdownItem]


class TaxComparisonResult(BaseModel):
    """Side-by-side Old vs New Regime comparison and recommendation."""

    financial_year: FinancialYear
    old_regime: RegimeResult
    new_regime: RegimeResult
    recommended_regime: Literal["old", "new", "equal"]
    savings: int
    explanation: str


class ParsedQueryResult(BaseModel):
    """Output of the plain-language parser (structured input or clarification prompt)."""

    status: Literal["complete", "needs_clarification", "out_of_scope"]
    tax_input: TaxInput | None = None
    clarifying_questions: list[str] = Field(default_factory=list)
    detected_contradictions: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    extracted_raw: dict[str, object] = Field(default_factory=dict)
