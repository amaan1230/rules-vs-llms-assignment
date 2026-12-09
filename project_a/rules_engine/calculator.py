"""Hand-coded deterministic Indian Income Tax calculation engine.

Covers FY 2024-25 (AY 2025-26) and FY 2025-26 (AY 2026-27) for salaried individuals
under both Old and New (Section 115BAC(1A)) tax regimes, with full clause traceability.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from project_a.rules_engine.models import (
    ClauseBreakdownItem,
    FinancialYear,
    RegimeName,
    RegimeResult,
    TaxComparisonResult,
    TaxInput,
)


def round_rupee(amount: float | Decimal) -> int:
    """Round an intermediate tax value to the nearest rupee (half-up)."""
    return int(Decimal(str(amount)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def round_nearest_10(amount: float | int) -> int:
    """Round off Total Income (Sec 288A) or Tax Payable (Sec 288B) to nearest Rs. 10."""
    integer = int(amount)
    if integer <= 0:
        return 0
    rem = integer % 10
    return integer + (10 - rem) if rem >= 5 else integer - rem


@dataclass(frozen=True)
class TaxConfig:
    """Configuration table for a given Financial Year."""

    financial_year: FinancialYear
    old_std_deduction: int
    new_std_deduction: int
    new_slabs: tuple[tuple[int | None, float], ...]
    new_87a_limit: int
    new_87a_max_rebate: int
    old_87a_limit: int = 500_000
    old_87a_max_rebate: int = 12_500
    cap_80c: int = 150_000
    cap_80ccd_1b: int = 50_000
    cap_80d_self_regular: int = 25_000
    cap_80d_self_senior: int = 50_000
    cap_80d_parents_regular: int = 25_000
    cap_80d_parents_senior: int = 50_000
    cap_24b: int = 200_000
    cess_rate: float = 0.04


TAX_CONFIGS: dict[FinancialYear, TaxConfig] = {
    "FY 2024-25": TaxConfig(
        financial_year="FY 2024-25",
        old_std_deduction=50_000,
        new_std_deduction=75_000,
        new_slabs=(
            (300_000, 0.00),
            (700_000, 0.05),
            (1_000_000, 0.10),
            (1_200_000, 0.15),
            (1_500_000, 0.20),
            (None, 0.30),
        ),
        new_87a_limit=700_000,
        new_87a_max_rebate=25_000,
    ),
    "FY 2025-26": TaxConfig(
        financial_year="FY 2025-26",
        old_std_deduction=50_000,
        new_std_deduction=75_000,
        new_slabs=(
            (400_000, 0.00),
            (800_000, 0.05),
            (1_200_000, 0.10),
            (1_600_000, 0.15),
            (2_000_000, 0.20),
            (2_400_000, 0.25),
            (None, 0.30),
        ),
        new_87a_limit=1_200_000,
        new_87a_max_rebate=60_000,
    ),
}


def _old_slabs_for_taxpayer(age: int, is_resident: bool) -> tuple[tuple[int | None, float], ...]:
    """Return Old Regime slabs based on age and residential status."""
    if is_resident and age >= 80:
        return (
            (500_000, 0.00),
            (1_000_000, 0.20),
            (None, 0.30),
        )
    if is_resident and age >= 60:
        return (
            (300_000, 0.00),
            (500_000, 0.05),
            (1_000_000, 0.20),
            (None, 0.30),
        )
    return (
        (250_000, 0.00),
        (500_000, 0.05),
        (1_000_000, 0.20),
        (None, 0.30),
    )


def _compute_slab_tax(
    taxable_income: int,
    slabs: tuple[tuple[int | None, float], ...],
) -> tuple[int, list[tuple[int, int, float, int]]]:
    """Compute progressive slab tax and return (total_slab_tax, per_band_breakdown).

    Matches official Income Tax Department calculator (itdcalc.js), which
    accumulates exact decimal slab taxes and truncates to integer rupees.
    """
    if taxable_income <= 0:
        return 0, []
    prev_limit = 0
    total_dec = Decimal("0")
    details: list[tuple[int, int, float, int]] = []
    for upper, rate in slabs:
        if taxable_income <= prev_limit:
            break
        band_high = taxable_income if upper is None else min(taxable_income, upper)
        band_income = max(0, band_high - prev_limit)
        band_dec = Decimal(str(band_income)) * Decimal(str(rate))
        if band_income > 0:
            details.append((prev_limit, band_high, rate, int(band_dec)))
        total_dec += band_dec
        if upper is None:
            break
        prev_limit = upper
    return int(total_dec), details


def _compute_surcharge_with_relief(
    taxable_income: int,
    tax_after_rebate: int,
    slabs: tuple[tuple[int | None, float], ...],
    regime: RegimeName,
) -> tuple[int, int, int, float, int | None]:
    """Compute surcharge and marginal relief across statutory thresholds.

    Returns:
        (raw_surcharge, marginal_relief, final_surcharge, surcharge_rate, threshold_used)
    """
    if tax_after_rebate <= 0 or taxable_income <= 5_000_000:
        return 0, 0, 0, 0.0, None

    if taxable_income <= 10_000_000:
        rate, prev_rate, threshold = 0.10, 0.00, 5_000_000
    elif taxable_income <= 20_000_000:
        rate, prev_rate, threshold = 0.15, 0.10, 10_000_000
    elif taxable_income <= 50_000_000 or regime == "new":
        # Under New Regime, surcharge is capped at 25% even above Rs. 5 crore.
        rate, prev_rate, threshold = 0.25, 0.15, 20_000_000
    else:
        rate, prev_rate, threshold = 0.37, 0.25, 50_000_000

    # Official ITD calculator truncates surcharge to whole rupees (parseInt), not half-up.
    raw_surcharge = int(Decimal(str(tax_after_rebate)) * Decimal(str(rate)))
    raw_total = tax_after_rebate + raw_surcharge

    tax_at_threshold, _ = _compute_slab_tax(threshold, slabs)
    surcharge_at_threshold = int(Decimal(str(tax_at_threshold)) * Decimal(str(prev_rate)))
    max_allowed = tax_at_threshold + surcharge_at_threshold + (taxable_income - threshold)

    if raw_total > max_allowed:
        relief = raw_total - max_allowed
        final_surcharge = max(0, raw_surcharge - relief)
    else:
        relief = 0
        final_surcharge = raw_surcharge

    return raw_surcharge, relief, final_surcharge, rate, threshold


class TaxRulesEngine:
    """Rule-based Indian Income Tax calculator for salaried individuals."""

    def __init__(self, configs: dict[FinancialYear, TaxConfig] | None = None) -> None:
        self.configs = configs or TAX_CONFIGS

    def calculate_regime(self, data: TaxInput, regime: RegimeName) -> RegimeResult:
        """Compute full tax liability and clause-level trace for one regime."""
        cfg = self.configs[data.financial_year]
        clauses: list[ClauseBreakdownItem] = []

        clauses.append(
            ClauseBreakdownItem(
                clause_id="Sec 15/17",
                description="Gross Salary Income",
                amount=data.gross_salary,
                formula=f"gross_salary = Rs. {data.gross_salary:,}",
            )
        )

        if regime == "old":
            hra_exempt = self._compute_hra(data)
            if hra_exempt > 0:
                hra_salary = data.basic_salary + data.da_retirement
                pct = 0.50 if data.is_metro else 0.40
                clauses.append(
                    ClauseBreakdownItem(
                        clause_id="Sec 10(13A) / Rule 2A",
                        description="HRA Exemption",
                        amount=hra_exempt,
                        formula=(
                            f"min(HRA={data.hra_received:,}, "
                            f"rent-10%={max(0, data.rent_paid - round_rupee(0.10 * hra_salary)):,}, "
                            f"{int(pct * 100)}%={round_rupee(pct * hra_salary):,})"
                        ),
                    )
                )

            income_after_hra = max(0, data.gross_salary - hra_exempt)
            std_ded = min(cfg.old_std_deduction, income_after_hra)
            if std_ded > 0:
                clauses.append(
                    ClauseBreakdownItem(
                        clause_id="Sec 16(ia)",
                        description="Standard Deduction (Old Regime)",
                        amount=std_ded,
                        formula=f"min({cfg.old_std_deduction:,}, {income_after_hra:,})",
                    )
                )

            net_salary = max(0, income_after_hra - std_ded)
            sec_24b = min(data.home_loan_interest, cfg.cap_24b, net_salary)
            if sec_24b > 0:
                clauses.append(
                    ClauseBreakdownItem(
                        clause_id="Sec 24(b) / Sec 71(3A)",
                        description="Self-Occupied Home Loan Interest Deduction",
                        amount=sec_24b,
                        formula=f"min({data.home_loan_interest:,}, {cfg.cap_24b:,}, {net_salary:,})",
                    )
                )

            gti = max(0, net_salary - sec_24b)
            ded_80c = min(data.section_80c, cfg.cap_80c)
            ded_80ccd1b = min(data.section_80ccd_1b, cfg.cap_80ccd_1b)
            self_80d_cap = (
                cfg.cap_80d_self_senior
                if (data.is_resident and data.age >= 60)
                else cfg.cap_80d_self_regular
            )
            parents_80d_cap = (
                cfg.cap_80d_parents_senior
                if data.parents_senior_citizen
                else cfg.cap_80d_parents_regular
            )
            ded_80d_self = min(data.health_insurance_self, self_80d_cap)
            ded_80d_parents = min(data.health_insurance_parents, parents_80d_cap)
            ded_80d = ded_80d_self + ded_80d_parents

            raw_via = ded_80c + ded_80ccd1b + ded_80d
            chapter_via = min(raw_via, gti)

            if ded_80c > 0:
                clauses.append(
                    ClauseBreakdownItem(
                        clause_id="Sec 80C",
                        description="Eligible 80C Investments/Payments",
                        amount=ded_80c,
                        formula=f"min({data.section_80c:,}, {cfg.cap_80c:,})",
                    )
                )
            if ded_80ccd1b > 0:
                clauses.append(
                    ClauseBreakdownItem(
                        clause_id="Sec 80CCD(1B)",
                        description="Additional NPS Contribution",
                        amount=ded_80ccd1b,
                        formula=f"min({data.section_80ccd_1b:,}, {cfg.cap_80ccd_1b:,})",
                    )
                )
            if ded_80d > 0:
                clauses.append(
                    ClauseBreakdownItem(
                        clause_id="Sec 80D",
                        description="Health Insurance (Self + Parents)",
                        amount=ded_80d,
                        formula=(
                            f"min({data.health_insurance_self:,}, {self_80d_cap:,}) + "
                            f"min({data.health_insurance_parents:,}, {parents_80d_cap:,})"
                        ),
                    )
                )
            if raw_via > gti:
                clauses.append(
                    ClauseBreakdownItem(
                        clause_id="Sec 80A(2)",
                        description="Chapter VI-A Capped at Gross Total Income",
                        amount=chapter_via,
                        formula=f"min({raw_via:,}, GTI={gti:,})",
                    )
                )

            taxable_exact = max(0, gti - chapter_via)
            slabs = _old_slabs_for_taxpayer(data.age, data.is_resident)
        else:
            hra_exempt = 0
            sec_24b = 0
            chapter_via = 0
            std_ded = min(cfg.new_std_deduction, data.gross_salary)
            if std_ded > 0:
                clauses.append(
                    ClauseBreakdownItem(
                        clause_id="Sec 16(ia)",
                        description="Standard Deduction (New Regime)",
                        amount=std_ded,
                        formula=f"min({cfg.new_std_deduction:,}, {data.gross_salary:,})",
                    )
                )
            taxable_exact = max(0, data.gross_salary - std_ded)
            slabs = cfg.new_slabs

        # Official Income Tax Department calculator (itdcalc.js) computes slab tax
        # directly on rupee-exact taxable income and reports rupee-exact total_tax.
        slab_tax, band_details = _compute_slab_tax(taxable_exact, slabs)
        for low, high, rate, btax in band_details:
            clauses.append(
                ClauseBreakdownItem(
                    clause_id="Sec 115BAC Slab" if regime == "new" else "First Schedule Slab",
                    description=f"Slab {low:,} to {high:,} @ {int(rate * 100)}%",
                    amount=btax,
                    formula=f"({high:,} - {low:,}) * {int(rate * 100)}% = {btax:,}",
                )
            )

        # Section 87A Rebate & Marginal Relief
        rebate_87a = 0
        marginal_relief_87a = 0
        if data.is_resident:
            if regime == "old":
                if taxable_exact <= cfg.old_87a_limit:
                    rebate_87a = min(slab_tax, cfg.old_87a_max_rebate)
                    if rebate_87a > 0:
                        clauses.append(
                            ClauseBreakdownItem(
                                clause_id="Sec 87A",
                                description="Rebate u/s 87A (Old Regime, TI <= 5L)",
                                amount=rebate_87a,
                                formula=f"min({slab_tax:,}, {cfg.old_87a_max_rebate:,})",
                            )
                        )
            else:
                if taxable_exact <= cfg.new_87a_limit:
                    rebate_87a = min(slab_tax, cfg.new_87a_max_rebate)
                    if rebate_87a > 0:
                        clauses.append(
                            ClauseBreakdownItem(
                                clause_id="Sec 87A",
                                description=f"Rebate u/s 87A (New Regime, TI <= {cfg.new_87a_limit:,})",
                                amount=rebate_87a,
                                formula=f"min({slab_tax:,}, {cfg.new_87a_max_rebate:,})",
                            )
                        )
                else:
                    excess_income = taxable_exact - cfg.new_87a_limit
                    if slab_tax > excess_income:
                        marginal_relief_87a = slab_tax - excess_income
                        clauses.append(
                            ClauseBreakdownItem(
                                clause_id="Sec 87A Proviso",
                                description="Marginal Relief u/s 87A (New Regime)",
                                amount=marginal_relief_87a,
                                formula=f"slab_tax({slab_tax:,}) - excess_income({excess_income:,})",
                            )
                        )

        tax_after_rebate = max(0, slab_tax - rebate_87a - marginal_relief_87a)

        raw_surcharge, surcharge_relief, surcharge, s_rate, s_thresh = (
            _compute_surcharge_with_relief(taxable_exact, tax_after_rebate, slabs, regime)
        )
        if raw_surcharge > 0:
            clauses.append(
                ClauseBreakdownItem(
                    clause_id="Surcharge",
                    description=f"Surcharge @ {int(s_rate * 100)}% (TI > {s_thresh:,})",
                    amount=raw_surcharge,
                    formula=f"{tax_after_rebate:,} * {int(s_rate * 100)}%",
                )
            )
        if surcharge_relief > 0:
            clauses.append(
                ClauseBreakdownItem(
                    clause_id="Surcharge Marginal Relief",
                    description=f"Marginal Relief at Rs. {s_thresh:,} Threshold",
                    amount=surcharge_relief,
                    formula=f"raw_total({tax_after_rebate + raw_surcharge:,}) - cap_at_{s_thresh:,}",
                )
            )

        tax_plus_surcharge = tax_after_rebate + surcharge
        cess = int((Decimal(str(tax_plus_surcharge)) * Decimal(str(cfg.cess_rate))))
        if cess > 0:
            clauses.append(
                ClauseBreakdownItem(
                    clause_id="Health & Education Cess",
                    description="4% Cess on Tax + Surcharge",
                    amount=cess,
                    formula=f"int({tax_plus_surcharge:,} * 4%) = {cess:,}",
                )
            )

        total_exact = tax_plus_surcharge + cess
        total_288b = round_nearest_10(total_exact)

        return RegimeResult(
            regime=regime,
            gross_salary=data.gross_salary,
            hra_exemption=hra_exempt,
            standard_deduction=std_ded,
            home_loan_interest_deduction=sec_24b,
            chapter_via_deductions=chapter_via,
            taxable_income_exact=taxable_exact,
            taxable_income=taxable_exact,
            slab_tax=slab_tax,
            rebate_87a=rebate_87a,
            marginal_relief_87a=marginal_relief_87a,
            tax_after_rebate=tax_after_rebate,
            surcharge_before_relief=raw_surcharge,
            surcharge_marginal_relief=surcharge_relief,
            surcharge=surcharge,
            cess=cess,
            total_tax=total_exact,
            total_tax_288b=total_288b,
            clauses=clauses,
        )

    @staticmethod
    def _compute_hra(data: TaxInput) -> int:
        """Compute HRA exemption u/s 10(13A) & Rule 2A."""
        if data.hra_received <= 0 or data.rent_paid <= 0:
            return 0
        salary_for_hra = data.basic_salary + data.da_retirement
        if salary_for_hra <= 0:
            return 0
        cond_1 = data.hra_received
        cond_2 = max(0, data.rent_paid - round_rupee(Decimal("0.10") * Decimal(str(salary_for_hra))))
        pct = Decimal("0.50") if data.is_metro else Decimal("0.40")
        cond_3 = round_rupee(pct * Decimal(str(salary_for_hra)))
        return min(cond_1, cond_2, cond_3)

    def compare(self, data: TaxInput) -> TaxComparisonResult:
        """Calculate both regimes and recommend the optimal choice."""
        old_res = self.calculate_regime(data, "old")
        new_res = self.calculate_regime(data, "new")

        if new_res.total_tax < old_res.total_tax:
            rec = "new"
            savings = old_res.total_tax - new_res.total_tax
            explanation = (
                f"New Regime ({data.financial_year}) saves Rs. {savings:,} "
                f"(New: Rs. {new_res.total_tax:,} vs Old: Rs. {old_res.total_tax:,})."
            )
        elif old_res.total_tax < new_res.total_tax:
            rec = "old"
            savings = new_res.total_tax - old_res.total_tax
            explanation = (
                f"Old Regime ({data.financial_year}) saves Rs. {savings:,} "
                f"(Old: Rs. {old_res.total_tax:,} vs New: Rs. {new_res.total_tax:,}) "
                f"due to exemptions/deductions of Rs. "
                f"{old_res.hra_exemption + old_res.standard_deduction + old_res.home_loan_interest_deduction + old_res.chapter_via_deductions:,}."
            )
        else:
            rec = "equal"
            savings = 0
            explanation = (
                f"Both regimes result in identical tax of Rs. {new_res.total_tax:,} "
                f"for {data.financial_year}."
            )

        return TaxComparisonResult(
            financial_year=data.financial_year,
            old_regime=old_res,
            new_regime=new_res,
            recommended_regime=rec,
            savings=savings,
            explanation=explanation,
        )


def calculate_tax(data: TaxInput) -> TaxComparisonResult:
    """Convenience function to compute Old vs New regime tax."""
    return TaxRulesEngine().compare(data)
