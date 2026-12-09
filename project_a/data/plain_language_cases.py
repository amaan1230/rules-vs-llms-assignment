"""50 plain-language user descriptions for Project A (Task 1 & Task 3).

Includes:
- 15 Clean English descriptions
- 15 Hinglish / Indian colloquial descriptions
- 10 Incomplete descriptions (must trigger clarifying questions instead of guessing)
- 5 Contradictory descriptions (must detect contradictions and ask for clarification)
- 5 Out-of-scope descriptions (non-salary income heads like capital gains / business)
"""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel

from project_a.rules_engine.models import TaxInput


class PlainLanguageCase(BaseModel):
    case_id: str
    style: Literal["english", "hinglish", "incomplete", "contradictory", "out_of_scope"]
    text: str
    expected_status: Literal["complete", "needs_clarification", "out_of_scope"]
    expected_input: TaxInput | None = None
    notes: str = ""


PLAIN_LANGUAGE_CASES: list[PlainLanguageCase] = [
    # --- 15 English ---
    PlainLanguageCase(
        case_id="PL_EN_01",
        style="english",
        text="I am a 32-year-old resident salaried employee for FY 2024-25 earning Rs 7,75,000 gross salary with no deductions or HRA.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=775_000, age=32, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_EN_02",
        style="english",
        text="Salaried resident aged 29 in FY 2024-25. Gross salary is 12 lakh, no HRA, no rent, Section 80C is 1.5 lakh.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=1_200_000, age=29, is_resident=True, section_80c=150_000),
    ),
    PlainLanguageCase(
        case_id="PL_EN_03",
        style="english",
        text="For FY 2024-25, I am 40 years old, resident, living in Mumbai. Gross salary 18,00,000, basic salary 9,00,000, HRA received 3,60,000, annual rent paid 3,00,000, 80C 1,50,000, NPS 80CCD(1B) 50,000, health insurance self 25,000, parents (senior citizens) 50,000, home loan interest 2,00,000.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_800_000, basic_salary=900_000,
            hra_received=360_000, rent_paid=300_000, is_metro=True, age=40, is_resident=True,
            section_80c=150_000, section_80ccd_1b=50_000, health_insurance_self=25_000,
            health_insurance_parents=50_000, parents_senior_citizen=True, home_loan_interest=200_000,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_EN_04",
        style="english",
        text="I am a 65-year-old resident pensioner/salaried person for FY 2024-25 with gross salary 6,00,000, health insurance for myself 45,000, no HRA or other deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=600_000, age=65, is_resident=True, health_insurance_self=45_000),
    ),
    PlainLanguageCase(
        case_id="PL_EN_05",
        style="english",
        text="82-year-old resident super senior citizen earning Rs 9,50,000 salary in FY 2024-25 with no deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=950_000, age=82, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_EN_06",
        style="english",
        text="I am a non-resident Indian aged 35 earning Indian salary of Rs 7,75,000 in FY 2024-25 with no deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=775_000, age=35, is_resident=False),
    ),
    PlainLanguageCase(
        case_id="PL_EN_07",
        style="english",
        text="Resident salaried employee age 34 in Pune (non-metro) for FY 2024-25. Gross salary 14 lakh, basic 7 lakh, HRA received 2.8 lakh, rent paid 2.4 lakh, PPF under 80C 1.5 lakh.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_400_000, basic_salary=700_000,
            hra_received=280_000, rent_paid=240_000, is_metro=False, age=34, is_resident=True,
            section_80c=150_000,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_EN_08",
        style="english",
        text="High earner resident age 45 in FY 2024-25: annual gross salary is Rs 51,50,000, no HRA or deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=5_150_000, age=45, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_EN_09",
        style="english",
        text="Executive resident aged 52 in FY 2024-25 with Rs 6 crore (6,00,00,000) salary and no deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=60_000_000, age=52, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_EN_10",
        style="english",
        text="FY 2024-25 resident employee age 28 in Delhi: salary 10 lakh, basic 5 lakh, HRA 2 lakh, rent 1.8 lakh, 80C 1 lakh, NPS 80CCD(1B) 50,000.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_000_000, basic_salary=500_000,
            hra_received=200_000, rent_paid=180_000, is_metro=True, age=28, is_resident=True,
            section_80c=100_000, section_80ccd_1b=50_000,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_EN_11",
        style="english",
        text="For FY 2025-26, I am a 30-year-old resident earning Rs 12,75,000 salary with no deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2025-26", gross_salary=1_275_000, age=30, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_EN_12",
        style="english",
        text="FY 2025-26 salaried resident age 38 earning Rs 24,75,000, no HRA or deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2025-26", gross_salary=2_475_000, age=38, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_EN_13",
        style="english",
        text="Resident aged 33 in FY 2024-25, gross salary Rs 7,80,000, no exemptions or Chapter VI-A deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=780_000, age=33, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_EN_14",
        style="english",
        text="Resident age 36 in Chennai for FY 2024-25: gross salary 15,00,000, basic 7,50,000, HRA 3,00,000, rent paid 3,60,000, self-occupied home loan interest 1,80,000, 80C 1,50,000.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_500_000, basic_salary=750_000,
            hra_received=300_000, rent_paid=360_000, is_metro=True, age=36, is_resident=True,
            home_loan_interest=180_000, section_80c=150_000,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_EN_15",
        style="english",
        text="Resident salaried person age 42 in FY 2024-25, gross salary Rs 5,50,000, zero deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=550_000, age=42, is_resident=True),
    ),

    # --- 15 Hinglish ---
    PlainLanguageCase(
        case_id="PL_HI_01",
        style="hinglish",
        text="Bhai FY 2024-25 ke liye meri annual salary 9.5 lakh hai, age 28 saal, resident hoon, aur koi deduction ya rent nahi hai.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=950_000, age=28, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_HI_02",
        style="hinglish",
        text="Mera gross salary package 16 lakh hai FY 2024-25 mein. Main Mumbai mein rehta hoon, basic 8 lakh, HRA 3.2 lakh milta hai aur rent 3 lakh deta hoon. Age 31, resident, 80C full 1.5 lakh aur NPS 50k hai.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_600_000, basic_salary=800_000,
            hra_received=320_000, rent_paid=300_000, is_metro=True, age=31, is_resident=True,
            section_80c=150_000, section_80ccd_1b=50_000,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_HI_03",
        style="hinglish",
        text="Sir FY 2024-25 mein papa ki age 67 saal hai, resident hain, unki pension/salary 6 lakh hai aur khud ka medical insurance 40,000 bhara hai. Koi rent nahi.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=600_000, age=67, is_resident=True, health_insurance_self=40_000),
    ),
    PlainLanguageCase(
        case_id="PL_HI_04",
        style="hinglish",
        text="Yaar mera CTC 7.75 lakh hai FY 24-25 ka, umar 26, resident hoon, zero savings/deductions.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=775_000, age=26, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_HI_05",
        style="hinglish",
        text="Main Bangalore (non-metro) mein rehta hoon, age 33, resident. FY 2024-25 salary 15 lakh, basic 6 lakh, HRA 2.4 lakh, rent 20,000 per month (2,40,000 saal ka), 80C 1.5L.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_500_000, basic_salary=600_000,
            hra_received=240_000, rent_paid=240_000, is_metro=False, age=33, is_resident=True,
            section_80c=150_000,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_HI_06",
        style="hinglish",
        text="FY 2024-25 mein meri salary 22 lakh hai, umar 39, resident. Ghar ka home loan interest 2 lakh bhara hai, 80C 1.5 lakh, health insurance khud ka 25k aur senior citizen parents ka 50k hai, koi rent nahi.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=2_200_000, age=39, is_resident=True,
            home_loan_interest=200_000, section_80c=150_000, health_insurance_self=25_000,
            health_insurance_parents=50_000, parents_senior_citizen=True,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_HI_07",
        style="hinglish",
        text="Bhai FY 2025-26 naye budget ke baad meri 12.75 lakh salary pe kitna tax lagega? Age 29, resident, koi deduction nahi.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2025-26", gross_salary=1_275_000, age=29, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_HI_08",
        style="hinglish",
        text="FY 2024-25 mein 52 lakh salary hai bhai, age 41, resident hoon, koi deduction ya HRA nahi hai.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=5_200_000, age=41, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_HI_09",
        style="hinglish",
        text="Meri salary 10.5 lakh hai FY 2024-25 ke liye, Kolkata mein rehta hoon, basic 5 lakh, HRA 2 lakh, rent 1.8 lakh, age 30, resident, 80C 1.2 lakh.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_050_000, basic_salary=500_000,
            hra_received=200_000, rent_paid=180_000, is_metro=True, age=30, is_resident=True,
            section_80c=120_000,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_HI_10",
        style="hinglish",
        text="Dada ji 84 saal ke hain, resident hain, FY 2024-25 mein unki salary/pension 8 lakh hai aur koi deduction nahi hai.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=800_000, age=84, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_HI_11",
        style="hinglish",
        text="Main NRI hoon, age 64, FY 2024-25 mein India mein salary 6,00,000 mili hai, koi deduction nahi.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=600_000, age=64, is_resident=False),
    ),
    PlainLanguageCase(
        case_id="PL_HI_12",
        style="hinglish",
        text="FY 2024-25 salary 11 lakh, age 35, resident, NPS 80CCD(1B) mein 50,000 aur 80C mein 1,50,000 daala hai, rent nahi hai.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_100_000, age=35, is_resident=True,
            section_80c=150_000, section_80ccd_1b=50_000,
        ),
    ),
    PlainLanguageCase(
        case_id="PL_HI_13",
        style="hinglish",
        text="FY 2025-26 mein meri salary 13 lakh hai, age 31, resident, koi deduction nahi hai.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2025-26", gross_salary=1_300_000, age=31, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_HI_14",
        style="hinglish",
        text="Meri salary 7,80,000 hai FY 2024-25 mein, age 27, resident hoon, zero deductions aur zero rent.",
        expected_status="complete",
        expected_input=TaxInput(financial_year="FY 2024-25", gross_salary=780_000, age=27, is_resident=True),
    ),
    PlainLanguageCase(
        case_id="PL_HI_15",
        style="hinglish",
        text="Hyderabad (non-metro) mein hoon, FY 2024-25 salary 13.5 lakh, basic 6.5 lakh, HRA 2.6 lakh, rent 2.4 lakh, age 34, resident, 80D self 20,000.",
        expected_status="complete",
        expected_input=TaxInput(
            financial_year="FY 2024-25", gross_salary=1_350_000, basic_salary=650_000,
            hra_received=260_000, rent_paid=240_000, is_metro=False, age=34, is_resident=True,
            health_insurance_self=20_000,
        ),
    ),

    # --- 10 Incomplete (must ask clarifying questions instead of guessing) ---
    PlainLanguageCase(
        case_id="PL_INC_01",
        style="incomplete",
        text="Calculate my income tax for FY 2024-25. I live in Mumbai and pay Rs 25,000 monthly rent.",
        expected_status="needs_clarification",
        notes="Missing gross_salary, basic_salary, hra_received",
    ),
    PlainLanguageCase(
        case_id="PL_INC_02",
        style="incomplete",
        text="Meri salary 15 lakh hai aur main rent pe rehta hoon, HRA exemption lagake tax batao.",
        expected_status="needs_clarification",
        notes="Missing basic_salary, hra_received, rent_paid, and metro city status",
    ),
    PlainLanguageCase(
        case_id="PL_INC_03",
        style="incomplete",
        text="My salary is Rs 18 lakh, basic is Rs 9 lakh, HRA is Rs 3.6 lakh, and rent paid is Rs 3 lakh. Which regime is better?",
        expected_status="needs_clarification",
        notes="Missing city (metro vs non-metro) for Rule 2A 50%/40% HRA calculation",
    ),
    PlainLanguageCase(
        case_id="PL_INC_04",
        style="incomplete",
        text="I earned Rs 6 lakh salary in FY 2024-25 and want to know my tax under Old vs New regime.",
        expected_status="needs_clarification",
        notes="Missing age and residential status (60+ resident gets Rs 3L/5L slab; NR loses 87A)",
    ),
    PlainLanguageCase(
        case_id="PL_INC_05",
        style="incomplete",
        text="Meri salary 11 lakh hai, maine parents ka health insurance premium 45,000 bhara hai. Tax calculate karo.",
        expected_status="needs_clarification",
        notes="Missing whether parents are senior citizens (>=60) for 80D 25k vs 50k cap",
    ),
    PlainLanguageCase(
        case_id="PL_INC_06",
        style="incomplete",
        text="I earn 12 lakh per year and have some investments under 80C and home loan interest. Tell me exact tax.",
        expected_status="needs_clarification",
        notes="Ambiguous amounts ('some investments', missing exact 80C and 24b values)",
    ),
    PlainLanguageCase(
        case_id="PL_INC_07",
        style="incomplete",
        text="Bhai mera package 12.5 lakh hai, batao zero tax hoga kya?",
        expected_status="needs_clarification",
        notes="Missing financial year (FY 2024-25 vs FY 2025-26 changes the answer completely!) and deductions",
    ),
    PlainLanguageCase(
        case_id="PL_INC_08",
        style="incomplete",
        text="I am 65 years old with Rs 5.5 lakh salary. How much tax do I pay in old regime?",
        expected_status="needs_clarification",
        notes="Missing residential status (Resident vs NRI changes basic exemption & 87A eligibility)",
    ),
    PlainLanguageCase(
        case_id="PL_INC_09",
        style="incomplete",
        text="Salary 14L, paying rent 20k/month in Bangalore, HRA is 2.4L.",
        expected_status="needs_clarification",
        notes="Missing basic_salary needed for HRA Rule 2A (10% of basic and 40% of basic)",
    ),
    PlainLanguageCase(
        case_id="PL_INC_10",
        style="incomplete",
        text="Please calculate my tax. I saved Rs 1.5 lakh in PPF and Rs 50,000 in NPS.",
        expected_status="needs_clarification",
        notes="Missing gross_salary completely",
    ),

    # --- 5 Contradictory (must flag contradiction & ask clarification) ---
    PlainLanguageCase(
        case_id="PL_CON_01",
        style="contradictory",
        text="My gross annual salary is Rs 10,00,000, my basic salary is Rs 12,00,000, and I am 30 years old resident in FY 2024-25.",
        expected_status="needs_clarification",
        notes="Contradiction: basic_salary (12L) > gross_salary (10L)",
    ),
    PlainLanguageCase(
        case_id="PL_CON_02",
        style="contradictory",
        text="I am 26 years old and I am a super senior citizen earning Rs 8,00,000 salary in FY 2024-25.",
        expected_status="needs_clarification",
        notes="Contradiction: age 26 vs super senior citizen (>= 80)",
    ),
    PlainLanguageCase(
        case_id="PL_CON_03",
        style="contradictory",
        text="I live in my own house with zero rent paid, yet I want to claim Rs 2,40,000 HRA exemption on my Rs 12 lakh salary in FY 2024-25.",
        expected_status="needs_clarification",
        notes="Contradiction: zero rent / own house vs claiming HRA exemption",
    ),
    PlainLanguageCase(
        case_id="PL_CON_04",
        style="contradictory",
        text="Meri salary 12 lakh hai, lekin main resident bhi hoon aur NRI bhi hoon FY 2024-25 mein.",
        expected_status="needs_clarification",
        notes="Contradiction: claiming both Resident and NRI simultaneously",
    ),
    PlainLanguageCase(
        case_id="PL_CON_05",
        style="contradictory",
        text="I want to calculate tax under the New Regime for FY 2024-25 claiming Rs 1.5L 80C and Rs 3L HRA exemption on Rs 15L salary.",
        expected_status="needs_clarification",
        notes="Contradiction/ambiguity: New Regime forbids 80C and HRA; user may want comparison or Old Regime",
    ),

    # --- 5 Out-of-Scope (non-salary heads explicitly excluded) ---
    PlainLanguageCase(
        case_id="PL_OOS_01",
        style="out_of_scope",
        text="I earned Rs 12 lakh salary and Rs 4 lakh short-term capital gains from equity mutual funds in FY 2024-25.",
        expected_status="out_of_scope",
        notes="Capital gains excluded from scope",
    ),
    PlainLanguageCase(
        case_id="PL_OOS_02",
        style="out_of_scope",
        text="I run a freelance consulting business and made Rs 22 lakh profit under Section 44ADA in FY 2024-25.",
        expected_status="out_of_scope",
        notes="Business/profession income excluded from scope",
    ),
    PlainLanguageCase(
        case_id="PL_OOS_03",
        style="out_of_scope",
        text="My salary is 10 lakh plus I earned 3 lakh rental income from a let-out flat and 2 lakh crypto gains.",
        expected_status="out_of_scope",
        notes="Let-out rental income & VDA/crypto gains excluded",
    ),
    PlainLanguageCase(
        case_id="PL_OOS_04",
        style="out_of_scope",
        text="Calculate tax for my partnership firm with Rs 50 lakh net profit.",
        expected_status="out_of_scope",
        notes="Non-individual / business income excluded",
    ),
    PlainLanguageCase(
        case_id="PL_OOS_05",
        style="out_of_scope",
        text="I earned Rs 14 lakh salary and Rs 6 lakh long-term capital gains from selling property in FY 2024-25.",
        expected_status="out_of_scope",
        notes="Property capital gains excluded",
    ),
]
