"""Held-out plain-language descriptions (never used while writing the regex parser).

The 50 cases in plain_language_cases.py were available while the deterministic parser
was being written, so 50/50 on them measures fit, not generalisation. These 20 were
written afterwards, in styles the regex was not tuned for, and are scored as-is.
"""

from __future__ import annotations

from project_a.data.plain_language_cases import PlainLanguageCase
from project_a.rules_engine.models import TaxInput

HOLDOUT_CASES: list[PlainLanguageCase] = [
    PlainLanguageCase(
        case_id="HO_01", style="english",
        text="FY 2024-25. I'm 31, resident in India. My CTC works out to Rs. 1,10,000 a month, nothing else - no investments, no rent, no loans.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=1_320_000, age=31, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="HO_02", style="english",
        text="Resident, forty-two years old, FY 2025-26, annual salary of fifteen lakh rupees, no deductions at all.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2025-26", gross_salary=1_500_000, age=42, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="HO_03", style="hinglish",
        text="Bhai meri salary 9.5 LPA hai, FY 2024-25, age 27, resident hoon. Koi deduction nahi hai, rent bhi nahi deta.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=950_000, age=27, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="HO_04", style="hinglish",
        text="FY 2025-26 ke liye batao. Main 58 saal ka resident hoon, salary 22 lakh saal ki, LIC aur PPF milake 1.5 lakh daala, NPS mein extra 50 hazaar.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2025-26", gross_salary=2_200_000, age=58, is_resident=True,
                                section_80c=150_000, section_80ccd_1b=50_000),
    ),
    PlainLanguageCase(
        case_id="HO_05", style="english",
        text="Resident, 36, FY 2024-25. Gross pay 16L. I pay 25k/month rent in Bengaluru; basic is 8L and my HRA is 3.2L per year.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=1_600_000, age=36, is_resident=True,
                                basic_salary=800_000, hra_received=320_000, rent_paid=300_000, is_metro=False),
    ),
    PlainLanguageCase(
        case_id="HO_06", style="english",
        text="FY 2024-25, resident aged 45, salary Rs 30,00,000. Interest on the loan for the flat I live in was 2.4 lakh. 80C maxed out.",
        expected_status="needs_clarification",
        notes="'80C maxed out' is not an explicit amount; must ask, not assume 1.5L",
    ),
    PlainLanguageCase(
        case_id="HO_07", style="incomplete",
        text="How much tax will I pay on 18 lakh?",
        expected_status="needs_clarification",
    ),
    PlainLanguageCase(
        case_id="HO_08", style="incomplete",
        text="I'm a resident, 29, earning 12 LPA, and I live on rent in Delhi.",
        expected_status="needs_clarification",
        notes="FY missing; rent/HRA/basic amounts missing",
    ),
    PlainLanguageCase(
        case_id="HO_09", style="incomplete",
        text="FY 2025-26, resident, salary 14 lakh, I bought health insurance for my parents.",
        expected_status="needs_clarification",
        notes="age missing; parents premium amount and age missing",
    ),
    PlainLanguageCase(
        case_id="HO_10", style="hinglish",
        text="Papa ki pension nahi, meri salary hai 8 lakh, FY 24-25, umar 33, resident. Mediclaim apne liye 18000 ka liya hai.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=800_000, age=33, is_resident=True,
                                health_insurance_self=18_000),
    ),
    PlainLanguageCase(
        case_id="HO_11", style="contradictory",
        text="FY 2024-25. I'm 40 and also 62 years old (resident). Salary 10 lakh, no deductions.",
        expected_status="needs_clarification",
    ),
    PlainLanguageCase(
        case_id="HO_12", style="contradictory",
        text="FY 2025-26, resident, 35. My total salary is 6 lakh but my basic alone is 9 lakh. No HRA.",
        expected_status="needs_clarification",
    ),
    PlainLanguageCase(
        case_id="HO_13", style="out_of_scope",
        text="FY 2024-25, resident 39, salary 20L and I also sold mutual funds this year for a profit of 3L.",
        expected_status="out_of_scope",
    ),
    PlainLanguageCase(
        case_id="HO_14", style="out_of_scope",
        text="I'm a doctor with my own clinic, earnings around 40 lakh in FY 2024-25, age 50, resident.",
        expected_status="out_of_scope",
    ),
    PlainLanguageCase(
        case_id="HO_15", style="english",
        text="Super senior citizen (84), resident, still drawing a salary of Rs 11,00,000 in FY 2024-25. Medical insurance premium for myself: 48,000. Nothing else.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=1_100_000, age=84, is_resident=True,
                                health_insurance_self=48_000),
    ),
    PlainLanguageCase(
        case_id="HO_16", style="english",
        text="I moved to Dubai in 2023 and I'm an NRI now. FY 2024-25 Indian salary 9 lakh, age 30, no deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=900_000, age=30, is_resident=False),
    ),
    PlainLanguageCase(
        case_id="HO_17", style="hinglish",
        text="Mera package 1.2 crore hai FY 2025-26 mein, age 47, resident, koi deduction nahi.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2025-26", gross_salary=12_000_000, age=47, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="HO_18", style="incomplete",
        text="FY 2024-25, resident, 52 years, salary 25 lakh, and I have a home loan.",
        expected_status="needs_clarification",
        notes="home-loan interest amount missing; also self-occupied vs let-out unknown",
    ),
    PlainLanguageCase(
        case_id="HO_19", style="english",
        text="For AY 2026-27 (so FY 2025-26): resident, age 29, salary 12,75,000, zero deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2025-26", gross_salary=1_275_000, age=29, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="HO_20", style="hinglish",
        text="Salary 7 lakh ke aas paas hai, FY 2024-25, resident, 26 saal.",
        expected_status="needs_clarification",
        notes="'ke aas paas' = approximately; must ask for exact salary",
    ),
]
