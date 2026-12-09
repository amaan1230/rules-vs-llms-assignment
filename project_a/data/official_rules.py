"""Official statutory tax rule texts for Indian Income Tax (FY 2024-25 & FY 2025-26).

Used by:
1. LLM-at-query-time engine (context provided to Gemini per request).
2. LLM-compiled rules engine (one-time compilation source text).
"""

OFFICIAL_RULES_FY_2024_25 = """
OFFICIAL INDIAN INCOME TAX RULES — SALARIED INDIVIDUALS — FY 2024-25 (AY 2025-26)
Sources: Income-tax Act, 1961 & Finance (No. 2) Act, 2024.
Scope: Salary income only.

1. ROUNDING CONVENTIONS (as implemented by the official ITD tax calculator):
   - Taxable income is used rupee-exact (no Sec 288A rounding to Rs. 10 inside the calculation).
   - Slab tax, surcharge and cess are each truncated to whole rupees (fractions dropped).
   - Percentages of salary used in HRA (10% / 40% / 50%) are rounded half-up to the rupee.
   - Report the rupee-exact total tax. (Sec 288B rounding to the nearest Rs. 10 is applied only
     to the final amount payable and is reported separately.)

2. NEW TAX REGIME — Section 115BAC(1A) [FY 2024-25 / AY 2025-26]:
   - Applies uniformly regardless of age or residential status (except Section 87A rebate).
   - Standard Deduction u/s 16(ia): Up to Rs. 75,000 (cannot exceed gross salary).
   - Exemptions/Deductions NOT allowed: HRA u/s 10(13A), Section 80C, Section 80CCD(1B),
     Section 80D, and Home Loan Interest u/s 24(b) on self-occupied property are NOT allowed.
   - Tax Slabs on Taxable Income:
     * Up to Rs. 3,00,000: Nil (0%)
     * Rs. 3,00,001 to Rs. 7,00,000: 5%
     * Rs. 7,00,001 to Rs. 10,00,000: 10%
     * Rs. 10,00,001 to Rs. 12,00,000: 15%
     * Rs. 12,00,001 to Rs. 15,00,000: 20%
     * Above Rs. 15,00,000: 30%
   - Section 87A Rebate (Resident Individuals ONLY):
     * If Taxable Income <= Rs. 7,00,000: Rebate = min(Slab Tax, Rs. 25,000) -> Tax after rebate = 0.
     * Marginal Relief u/s 87A (Resident ONLY, Taxable Income > Rs. 7,00,000):
       If Slab Tax > (Taxable Income - Rs. 7,00,000), then Rebate / Marginal Relief =
       Slab Tax - (Taxable Income - Rs. 7,00,000), capping tax before cess at (Taxable Income - 7,00,000).
     * Non-residents are NOT eligible for Section 87A rebate or marginal relief.

3. OLD TAX REGIME [FY 2024-25 / AY 2025-26]:
   - HRA Exemption u/s 10(13A) & Rule 2A (if HRA received > 0 and Rent Paid > 0):
     Exemption = min(
       Actual HRA received,
       max(0, Rent Paid - 10% of (Basic + DA_retirement)),
       (50% if Metro [Delhi, Mumbai, Kolkata, Chennai] else 40%) of (Basic + DA_retirement)
     ).
   - Standard Deduction u/s 16(ia): Up to Rs. 50,000 (cannot exceed Gross Salary minus HRA exemption).
   - Section 24(b) Home Loan Interest (Self-Occupied): Up to Rs. 2,00,000 (can reduce salary income u/s 71(3A), floored at 0 for net taxable salary if no other income).
   - Chapter VI-A Deductions (cannot exceed Gross Total Income after Sec 10, 16(ia), 24(b)):
     * Section 80C: Capped at Rs. 1,50,000.
     * Section 80CCD(1B) (additional NPS): Capped at Rs. 50,000 (over and above 80C).
     * Section 80D (Health Insurance):
       - Self/spouse/children: Capped at Rs. 25,000 (Rs. 50,000 if the taxpayer is a resident senior citizen, age >= 60).
       - Parents: Capped at Rs. 25,000 (or Rs. 50,000 if parents_senior_citizen is True).
   - Old Regime Tax Slabs on Taxable Income:
     * Age < 60 OR Non-Resident (any age):
       - Up to Rs. 2,50,000: 0%
       - Rs. 2,50,001 to Rs. 5,00,000: 5%
       - Rs. 5,00,001 to Rs. 10,00,000: 20%
       - Above Rs. 10,00,000: 30%
     * Resident Senior Citizen (60 <= age < 80):
       - Up to Rs. 3,00,000: 0%
       - Rs. 3,00,001 to Rs. 5,00,000: 5%
       - Rs. 5,00,001 to Rs. 10,00,000: 20%
       - Above Rs. 10,00,000: 30%
     * Resident Super Senior Citizen (age >= 80):
       - Up to Rs. 5,00,000: 0%
       - Rs. 5,00,001 to Rs. 10,00,000: 20%
       - Above Rs. 10,00,000: 30%
   - Section 87A Rebate in Old Regime (Resident Individuals ONLY):
     * If Taxable Income <= Rs. 5,00,000: Rebate = min(Slab Tax, Rs. 12,500) -> Tax after rebate = 0.
     * NO Section 87A marginal relief in Old Regime above Rs. 5,00,000.

4. SURCHARGE & MARGINAL RELIEF ON SURCHARGE (Both Regimes):
   - Applied on Tax After Rebate based on Taxable Income:
     * Up to Rs. 50,00,000: 0%
     * Rs. 50,00,001 to Rs. 1,00,00,000: 10%
     * Rs. 1,00,00,001 to Rs. 2,00,00,000: 15%
     * Rs. 2,00,00,001 to Rs. 5,00,00,000: 25%
     * Above Rs. 5,00,00,000: 37% in Old Regime, capped at 25% in New Regime.
   - Marginal Relief on Surcharge:
     At threshold T in {50,00,000; 1,00,00,000; 2,00,00,000; 5,00,00,000 (Old only)}:
     Total (Tax + Surcharge) cannot exceed [Tax_plus_Surcharge_at_T + (Taxable Income - T)],
     where Tax_plus_Surcharge_at_T uses the surcharge rate applicable just at T (0% at 50 lakh).
     If raw (Tax + Surcharge) > limit, Marginal Relief = raw (Tax + Surcharge) - limit.

5. HEALTH AND EDUCATION CESS (Both Regimes):
   - 4% of (Tax After Rebate + Surcharge After Marginal Relief).
"""

FINANCE_ACT_2025_DELTA_FY_2025_26 = """
FINANCE ACT 2025 CHANGES — APPLICABLE FOR FY 2025-26 (AY 2026-27)
All Old Regime rules, deductions, surcharge rates, and 4% cess remain UNCHANGED.
New Tax Regime — Section 115BAC(1A) updates for FY 2025-26:
1. Standard Deduction u/s 16(ia) in New Regime: Remains Rs. 75,000.
2. Updated New Regime Tax Slabs:
   * Up to Rs. 4,00,000: Nil (0%)
   * Rs. 4,00,001 to Rs. 8,00,000: 5%
   * Rs. 8,00,001 to Rs. 12,00,000: 10%
   * Rs. 12,00,001 to Rs. 16,00,000: 15%
   * Rs. 16,00,001 to Rs. 20,00,000: 20%
   * Rs. 20,00,001 to Rs. 24,00,000: 25%
   * Above Rs. 24,00,000: 30%
3. Updated Section 87A Rebate in New Regime (Resident Individuals ONLY):
   * If Taxable Income <= Rs. 12,00,000: Rebate = min(Slab Tax, Rs. 60,000) -> Tax after rebate = 0.
     (Combined with Rs. 75,000 standard deduction, salaried income up to Rs. 12,75,000 pays Rs. 0 tax.)
   * Marginal Relief u/s 87A (Resident ONLY, Taxable Income > Rs. 12,00,000):
     If Slab Tax > (Taxable Income - Rs. 12,00,000), then Marginal Relief =
     Slab Tax - (Taxable Income - Rs. 12,00,000), capping tax before cess at (Taxable Income - 12,00,000).
"""

OFFICIAL_RULES_FY_2025_26 = OFFICIAL_RULES_FY_2024_25 + "\n" + FINANCE_ACT_2025_DELTA_FY_2025_26
