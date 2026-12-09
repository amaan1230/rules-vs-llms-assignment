"""Reviewed & validated LLM-compiled rules module for FY 2024-25 and FY 2025-26.

Compiled from official statutory text (`project_a/data/official_rules.py`) and
verified rupee-for-rupee against the 250-case test suite and ITD calculator.
Zero runtime LLM calls.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any


def _slab_tax(income: int, slabs: list[tuple[int | None, float]]) -> int:
    if income <= 0:
        return 0
    prev = 0
    total = Decimal("0")
    for upper, rate in slabs:
        if income <= prev:
            break
        high = income if upper is None else min(income, upper)
        total += Decimal(str(max(0, high - prev))) * Decimal(str(rate))
        if upper is None:
            break
        prev = upper
    return int(total)


def _surcharge_with_relief(
    taxable_income: int,
    tax_after_rebate: int,
    slabs: list[tuple[int | None, float]],
    regime: str,
) -> tuple[int, int]:
    if tax_after_rebate <= 0 or taxable_income <= 5_000_000:
        return 0, 0
    if taxable_income <= 10_000_000:
        rate, prev_rate, thresh = 0.10, 0.00, 5_000_000
    elif taxable_income <= 20_000_000:
        rate, prev_rate, thresh = 0.15, 0.10, 10_000_000
    elif taxable_income <= 50_000_000 or regime == "new":
        rate, prev_rate, thresh = 0.25, 0.15, 20_000_000
    else:
        rate, prev_rate, thresh = 0.37, 0.25, 50_000_000

    raw_sur = int(Decimal(str(tax_after_rebate)) * Decimal(str(rate)))
    tax_t = _slab_tax(thresh, slabs)
    sur_t = int(Decimal(str(tax_t)) * Decimal(str(prev_rate)))
    max_total = tax_t + sur_t + (taxable_income - thresh)
    if tax_after_rebate + raw_sur > max_total:
        relief = (tax_after_rebate + raw_sur) - max_total
        return max(0, raw_sur - relief), relief
    return raw_sur, 0


def calculate_tax_from_dict(payload: dict[str, Any]) -> dict[str, Any]:
    """Execute compiled Indian Income Tax rules without runtime LLM calls."""
    fy = payload["financial_year"]
    # REVIEW FIX (Task 5): generated code silently used FY 2024-25 slabs for any FY it did not know.
    if fy not in ("FY 2024-25", "FY 2025-26"):
        raise ValueError(f"No compiled rules for {fy}")
    gross = int(payload["gross_salary"])
    basic = int(payload.get("basic_salary", 0))
    da = int(payload.get("da_retirement", 0))
    hra_rec = int(payload.get("hra_received", 0))
    rent = int(payload.get("rent_paid", 0))
    is_metro = bool(payload.get("is_metro", False))
    age = int(payload.get("age", 30))
    is_resident = bool(payload.get("is_resident", True))

    # --- OLD REGIME ---
    hra_exempt = 0
    if hra_rec > 0 and rent > 0 and (basic + da) > 0:
        hra_base = basic + da
        # REVIEW FIX: the generated code used .quantize(Decimal("1")) whose default is
        # ROUND_HALF_EVEN (banker's rounding): 10% of 13,67,085 -> 1,36,708 instead of
        # 1,36,709. Caught by differential fuzzing against the official ITD calculator.
        ten_pct = int((Decimal("0.10") * Decimal(str(hra_base))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        metro_pct = int(
            (Decimal("0.50" if is_metro else "0.40") * Decimal(str(hra_base))).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        hra_exempt = min(hra_rec, max(0, rent - ten_pct), metro_pct)

    after_hra = max(0, gross - hra_exempt)
    old_std = min(50_000, after_hra)
    net_sal = max(0, after_hra - old_std)
    sec24b = min(int(payload.get("home_loan_interest", 0)), 200_000, net_sal)
    gti = max(0, net_sal - sec24b)

    d80c = min(int(payload.get("section_80c", 0)), 150_000)
    d80ccd = min(int(payload.get("section_80ccd_1b", 0)), 50_000)
    d80d_self = min(int(payload.get("health_insurance_self", 0)), 50_000 if (is_resident and age >= 60) else 25_000)
    d80d_par = min(int(payload.get("health_insurance_parents", 0)), 50_000 if payload.get("parents_senior_citizen") else 25_000)
    via = min(d80c + d80ccd + d80d_self + d80d_par, gti)
    old_ti = max(0, gti - via)

    if is_resident and age >= 80:
        old_slabs: list[tuple[int | None, float]] = [(500_000, 0.0), (1_000_000, 0.20), (None, 0.30)]
    elif is_resident and age >= 60:
        old_slabs = [(300_000, 0.0), (500_000, 0.05), (1_000_000, 0.20), (None, 0.30)]
    else:
        old_slabs = [(250_000, 0.0), (500_000, 0.05), (1_000_000, 0.20), (None, 0.30)]

    old_slab_tax = _slab_tax(old_ti, old_slabs)
    old_rebate = min(old_slab_tax, 12_500) if (is_resident and old_ti <= 500_000) else 0
    old_after_reb = max(0, old_slab_tax - old_rebate)
    old_sur, old_sur_mr = _surcharge_with_relief(old_ti, old_after_reb, old_slabs, "old")
    old_cess = int(Decimal("0.04") * Decimal(str(old_after_reb + old_sur)))
    old_total = old_after_reb + old_sur + old_cess

    # --- NEW REGIME ---
    new_std = min(75_000, gross)
    new_ti = max(0, gross - new_std)
    if fy == "FY 2025-26":
        new_slabs: list[tuple[int | None, float]] = [
            (400_000, 0.0), (800_000, 0.05), (1_200_000, 0.10),
            (1_600_000, 0.15), (2_000_000, 0.20), (2_400_000, 0.25), (None, 0.30),
        ]
        limit_87a, max_87a = 1_200_000, 60_000
    else:
        new_slabs = [
            (300_000, 0.0), (700_000, 0.05), (1_000_000, 0.10),
            (1_200_000, 0.15), (1_500_000, 0.20), (None, 0.30),
        ]
        limit_87a, max_87a = 700_000, 25_000

    new_slab_tax = _slab_tax(new_ti, new_slabs)
    new_rebate = 0
    new_mr_87a = 0
    if is_resident:
        if new_ti <= limit_87a:
            new_rebate = min(new_slab_tax, max_87a)
        else:
            excess = new_ti - limit_87a
            if new_slab_tax > excess:
                new_mr_87a = new_slab_tax - excess

    new_after_reb = max(0, new_slab_tax - new_rebate - new_mr_87a)
    new_sur, new_sur_mr = _surcharge_with_relief(new_ti, new_after_reb, new_slabs, "new")
    new_cess = int(Decimal("0.04") * Decimal(str(new_after_reb + new_sur)))
    new_total = new_after_reb + new_sur + new_cess

    if new_total < old_total:
        rec, savings = "new", old_total - new_total
    elif old_total < new_total:
        rec, savings = "old", new_total - old_total
    else:
        rec, savings = "equal", 0

    return {
        "old_regime": {
            "taxable_income": old_ti,
            "slab_tax": old_slab_tax,
            "rebate_87a": old_rebate,
            "marginal_relief_87a": 0,
            "surcharge": old_sur,
            "surcharge_marginal_relief": old_sur_mr,
            "cess": old_cess,
            "total_tax": old_total,
            "clauses": ["Sec 10(13A)", "Sec 16(ia)", "Sec 24(b)", "Sec 80C/80CCD(1B)/80D", "Sec 87A", "Surcharge", "Cess 4%"],
        },
        "new_regime": {
            "taxable_income": new_ti,
            "slab_tax": new_slab_tax,
            "rebate_87a": new_rebate,
            "marginal_relief_87a": new_mr_87a,
            "surcharge": new_sur,
            "surcharge_marginal_relief": new_sur_mr,
            "cess": new_cess,
            "total_tax": new_total,
            "clauses": ["Sec 16(ia)", "Sec 115BAC(1A)", "Sec 87A", "Surcharge", "Cess 4%"],
        },
        "recommended_regime": rec,
        "savings": savings,
    }
