"""Plain-language tax input parser with contradiction detection & clarifying questions.

Design choice (Hybrid):
- Primary parser: Gemini Free Tier extracts structured fields from English/Hinglish
  without guessing missing values (instructed to emit null when omitted or vague).
- Post-extraction deterministic validator: Checks statutory completeness, numeric
  consistency, contradictions, and out-of-scope income heads, generating targeted
  clarifying questions whenever anything is missing or ambiguous.
- Deterministic fallback parser: Regex/keyword parser for offline unit tests and
  quota-exhausted environments.
"""

from __future__ import annotations

import re
from typing import Any

from common.gemini_client import GeminiClient, LLMCallMetrics
from project_a.rules_engine.models import ParsedQueryResult, TaxInput

METRO_CITIES = {"mumbai", "delhi", "new delhi", "kolkata", "chennai"}
NON_METRO_CITIES = {"pune", "bangalore", "bengaluru", "hyderabad", "ahmedabad", "jaipur", "noida", "gurgaon", "gurugram", "lucknow", "chandigarh"}

OUT_OF_SCOPE_PATTERNS = [
    (r"\b(?:capital\s*gains?|stcg|ltcg|equity\s*gains?|selling\s*property)\b", "Capital gains are outside salary-only scope."),
    (r"\b(?:freelance|consulting\s*business|business\s*income|net\s*profit|44ad|44ada|partnership\s*firm)\b", "Business/profession or firm income is outside salary-only scope."),
    (r"\b(?:rental\s*income|let-?out|crypto\s*gains?|vda)\b", "Rental income / VDA crypto gains are outside salary-only scope."),
]

_EXTRACTION_SYSTEM_PROMPT = """You are an Indian income-tax intake parser for salaried individuals.
Extract ONLY explicitly stated facts into JSON. NEVER guess, assume, or infer missing numbers or flags.
If a field is not explicitly stated or is vague (e.g., "some investments"), set it to null.

Output a JSON object with these exact keys:
- "financial_year": "FY 2024-25" or "FY 2025-26" or null (map "FY 24-25" -> "FY 2024-25", "FY 25-26" -> "FY 2025-26")
- "gross_salary": integer in INR or null (convert lakhs/L to *100000, crore/Cr to *10000000, k to *1000; multiply monthly*12 ONLY if explicitly monthly)
- "basic_salary": integer in INR or null
- "da_retirement": integer in INR or 0 if not mentioned
- "hra_received": integer in INR or null
- "rent_paid": integer in INR or null (annualized if explicitly monthly like "20,000 per month")
- "is_metro": boolean or null (true ONLY for Delhi, Mumbai, Kolkata, Chennai; false if non-metro city or explicitly non-metro)
- "age": integer or null
- "is_resident": boolean or null (true if resident/Indian resident; false if NRI/non-resident; null if omitted)
- "section_80c": integer in INR or null (0 if user explicitly says no/zero deductions)
- "section_80ccd_1b": integer in INR or null (0 if user explicitly says no/zero deductions)
- "health_insurance_self": integer in INR or null (0 if user explicitly says no/zero deductions)
- "health_insurance_parents": integer in INR or null (0 if user explicitly says no/zero deductions)
- "parents_senior_citizen": boolean or null
- "home_loan_interest": integer in INR or null (0 if user explicitly says no/zero deductions)
- "mentions_no_deductions": boolean (true if user explicitly states no/zero deductions/savings)
- "mentions_no_rent": boolean (true if user explicitly states zero rent / own house / no rent)
- "mentions_hra_or_rent": boolean (true if user mentions HRA or paying rent)
- "vague_amounts": list of field names described vaguely (e.g. ["section_80c", "home_loan_interest"])
- "contradictions": list of contradiction strings detected in the text
- "out_of_scope_reasons": list of out-of-scope income heads mentioned (capital gains, business, rental income, crypto, non-individual)
"""


def _validate_and_build_result(text: str, raw: dict[str, Any]) -> ParsedQueryResult:
    """Apply deterministic statutory checks to extracted fields (never guess)."""
    low = text.lower()
    out_of_scope = list(raw.get("out_of_scope_reasons") or [])
    for pat, reason in OUT_OF_SCOPE_PATTERNS:
        if re.search(pat, low) and reason not in out_of_scope:
            out_of_scope.append(reason)
    if out_of_scope:
        return ParsedQueryResult(
            status="out_of_scope",
            clarifying_questions=[
                "This engine supports salary income only. Please remove non-salary income heads or consult a full ITR filing tool."
            ],
            detected_contradictions=out_of_scope,
            extracted_raw=raw,
        )

    contradictions: list[str] = list(raw.get("contradictions") or [])
    questions: list[str] = []
    missing: list[str] = []

    gross = raw.get("gross_salary")
    basic = raw.get("basic_salary")
    da = raw.get("da_retirement") or 0
    hra = raw.get("hra_received")
    rent = raw.get("rent_paid")
    is_metro = raw.get("is_metro")
    age = raw.get("age")
    is_resident = raw.get("is_resident")
    fy = raw.get("financial_year")
    mentions_no_rent = bool(raw.get("mentions_no_rent"))
    mentions_hra_or_rent = bool(raw.get("mentions_hra_or_rent"))

    # Contradiction checks
    if gross is not None and basic is not None and (basic + da) > gross:
        contradictions.append(
            f"Basic salary + DA (Rs. {basic + da:,}) exceeds Gross Salary (Rs. {gross:,})."
        )
        questions.append("Your basic salary exceeds gross salary. Which figure is your total gross salary and which is basic?")

    if age is not None:
        if "super senior" in low and age < 80:
            contradictions.append(f"Age {age} contradicts 'super senior citizen' (requires age >= 80).")
            questions.append("You mentioned being a super senior citizen (80+) along with age under 80. Please confirm your exact age.")
        elif re.search(r"\bsenior\s*citizen\b", low) and "parents" not in low and "papa" not in low and age < 60:
            contradictions.append(f"Age {age} contradicts 'senior citizen' (requires age >= 60).")
            questions.append("Please confirm your exact age (senior citizen status requires age 60+).")

    if (mentions_no_rent or rent == 0) and (
        "claim" in low and "hra" in low
    ) and (hra or 0) > 0:
        contradictions.append("Cannot claim HRA exemption u/s 10(13A) while paying zero rent / living in an owned house.")
        questions.append("You mentioned paying no rent / living in an own house while claiming HRA exemption. Do you actually pay rent?")

    has_res = bool(re.search(r"\bresident\b", low)) and not bool(re.search(r"\bnon[-\s]?resident\b", low))
    has_nri = bool(re.search(r"\b(?:nri|non[-\s]?resident)\b", low))
    if has_res and has_nri:
        contradictions.append("Both Resident and NRI (Non-Resident) status were claimed simultaneously.")
        questions.append("Are you a Resident Individual or a Non-Resident (NRI) for tax purposes this financial year?")

    if ("new regime" in low or "new tax regime" in low) and not ("compare" in low or "vs" in low or "better" in low):
        if (raw.get("section_80c") or 0) > 0 or (raw.get("hra_received") or 0) > 0 or (raw.get("home_loan_interest") or 0) > 0:
            if "claiming" in low or "claim" in low:
                contradictions.append("New Regime does not allow Section 80C, HRA, or Section 24(b) deductions.")
                questions.append("Sections 80C/HRA are disallowed under the New Regime. Do you want a comparison with the Old Regime or New Regime without those deductions?")

    # Missing/ambiguous required fields (never guess!)
    if gross is None:
        missing.append("gross_salary")
        questions.append("What is your total annual gross salary (in INR)?")

    if fy is None:
        missing.append("financial_year")
        questions.append("Which financial year is this for: FY 2024-25 (AY 2025-26) or FY 2025-26 (AY 2026-27)?")

    if age is None:
        missing.append("age")
        questions.append("What is your age (needed to determine Old Regime slab: <60, 60-79, or 80+)?")

    if is_resident is None:
        missing.append("is_resident")
        questions.append("Are you a Resident in India for tax purposes (required for Section 87A rebate eligibility)?")

    vague = raw.get("vague_amounts") or []
    if vague:
        missing.extend(vague)
        questions.append(f"Please provide exact rupee amounts for: {', '.join(vague)}.")

    if mentions_hra_or_rent and not mentions_no_rent:
        if hra is None:
            missing.append("hra_received")
            questions.append("What is your annual HRA component received from your employer?")
        if rent is None:
            missing.append("rent_paid")
            questions.append("What is the total annual rent you paid?")
        if basic is None:
            missing.append("basic_salary")
            questions.append("What is your annual basic salary (needed for HRA Rule 2A)?")
        if is_metro is None:
            missing.append("is_metro")
            questions.append("Do you live in a metro city (Delhi, Mumbai, Kolkata, or Chennai) or a non-metro city?")

    if (raw.get("health_insurance_parents") or 0) > 0 and raw.get("parents_senior_citizen") is None:
        missing.append("parents_senior_citizen")
        questions.append("Are either of your parents senior citizens (age 60+), which raises the Section 80D cap from Rs. 25,000 to Rs. 50,000?")

    if contradictions or questions:
        return ParsedQueryResult(
            status="needs_clarification",
            clarifying_questions=questions,
            detected_contradictions=contradictions,
            missing_fields=sorted(set(missing)),
            extracted_raw=raw,
        )

    # Defaults for explicitly unmentioned optional deductions ONLY when user didn't mention vague/HRA
    tax_input = TaxInput(
        financial_year=fy,  # type: ignore[arg-type]
        gross_salary=int(gross),
        basic_salary=int(basic or 0),
        da_retirement=int(da or 0),
        hra_received=int(hra or 0),
        rent_paid=int(rent or 0),
        is_metro=bool(is_metro) if is_metro is not None else False,
        age=int(age),
        is_resident=bool(is_resident),
        section_80c=int(raw.get("section_80c") or 0),
        section_80ccd_1b=int(raw.get("section_80ccd_1b") or 0),
        health_insurance_self=int(raw.get("health_insurance_self") or 0),
        health_insurance_parents=int(raw.get("health_insurance_parents") or 0),
        parents_senior_citizen=bool(raw.get("parents_senior_citizen") or False),
        home_loan_interest=int(raw.get("home_loan_interest") or 0),
    )
    return ParsedQueryResult(
        status="complete",
        tax_input=tax_input,
        extracted_raw=raw,
    )


def _parse_indian_amount(num_str: str, unit_str: str | None) -> int:
    val = float(num_str.replace(",", ""))
    unit = (unit_str or "").lower().strip()
    if unit in {"cr", "crore", "crores"}:
        val *= 10_000_000
    elif unit in {"l", "lac", "lacs", "lakh", "lakhs"}:
        val *= 100_000
    elif unit in {"k"}:
        val *= 1_000
    return int(round(val))


def _extract_amount_after(text: str, keywords: list[str]) -> int | None:
    amt_pat = r"(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|l|k)?\b"
    for kw in keywords:
        m = re.search(rf"{kw}[^.\n;0-9]{{0,30}}{amt_pat}", text, re.I)
        if m:
            val = _parse_indian_amount(m.group(1), m.group(2))
            tail = text[m.end():m.end() + 20].lower()
            if "per month" in tail or "/month" in tail or "monthly" in tail or "/mo" in tail:
                val *= 12
            return val
    return None


class DeterministicNLParser:
    """Regex/heuristic parser for offline unit testing and fallback."""

    def parse(self, text: str) -> ParsedQueryResult:
        low = text.lower()
        raw: dict[str, Any] = {}

        # Financial year
        if re.search(r"(?:fy\s*2025[-\s]?26|fy\s*25[-\s]?26|ay\s*2026[-\s]?27)", low):
            raw["financial_year"] = "FY 2025-26"
        elif re.search(r"(?:fy\s*2024[-\s]?25|fy\s*24[-\s]?25|ay\s*2025[-\s]?26)", low):
            raw["financial_year"] = "FY 2024-25"
        else:
            raw["financial_year"] = None

        # Mask FY/AY strings and age phrases so their numbers aren't mistaken for rupee amounts
        cleaned = re.sub(r"\b(?:fy|ay)\s*\d{2,4}(?:\s*-\s*\d{2,4})?\b", " ", text, flags=re.I)
        cleaned = re.sub(r"\b(?:age(?:d)?|umar)\s*(?:is)?\s*[:=]?\s*\d{1,3}\b", " ", cleaned, flags=re.I)

        # Gross salary: prefer explicit "<amount> salary/ctc/package" or "salary <amount>"
        gross = None
        m_pre = re.search(
            r"(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|l|k)\s*(?:\([^)]+\)\s*)?(?:annual\s*)?(?:salary|ctc|package)",
            cleaned,
            re.I,
        )
        if m_pre:
            gross = _parse_indian_amount(m_pre.group(1), m_pre.group(2))
        if gross is None:
            gross = _extract_amount_after(
                cleaned,
                [r"gross\s*(?:annual\s*)?salary", r"annual\s*salary", r"salary(?:/pension)?", r"\bpackage\b", r"\bctc\b", r"\bearning\b", r"\bearn\b"],
            )
        raw["gross_salary"] = gross

        raw["basic_salary"] = _extract_amount_after(cleaned, [r"\bbasic\s*(?:salary)?\b"])
        raw["hra_received"] = _extract_amount_after(cleaned, [r"\bhra\b(?:\s*(?:component|exemption|received|is))?"])
        raw["rent_paid"] = _extract_amount_after(cleaned, [r"(?:annual\s*)?\brent\b(?:\s*(?:paid|is))?", r"paying\s*\brent\b"])
        raw["section_80c"] = _extract_amount_after(cleaned, [r"(?:section\s*)?\b80c\b", r"\bppf\b\s*under\s*80c", r"\bppf\b"])
        raw["section_80ccd_1b"] = _extract_amount_after(cleaned, [r"\b80ccd\s*\(?\s*1b\s*\)?", r"\bnps\b"])
        raw["home_loan_interest"] = _extract_amount_after(cleaned, [r"home\s*loan\s*interest", r"\b24\s*\(?\s*b\s*\)?"])

        # 80D self & parents
        d_self = _extract_amount_after(
            cleaned,
            [r"health\s*insurance\s*(?:for\s*)?(?:myself|self)", r"health\s*insurance\s*khud\s*ka", r"khud\s*ka\s*medical\s*insurance", r"medical\s*insurance", r"\b80d\s*self\b"],
        )
        d_parents = _extract_amount_after(
            cleaned,
            [r"\bparents\b\s*(?:\([^)]+\))?", r"\bparents\s*ka\s*(?:health|medical)\s*insurance"],
        )
        raw["health_insurance_self"] = d_self
        raw["health_insurance_parents"] = d_parents
        if re.search(r"parents.*senior|senior\s*citizen\s*parents", low):
            raw["parents_senior_citizen"] = True

        # Age (word-bounded so 'package' never matches 'age')
        age_match = re.search(
            r"(?:\b(?:age(?:d)?|umar)\b(?:\s*is)?\s*[:=]?\s*(\d{1,3})|(\d{1,3})[-\s]*(?:year|yr|saal)[-\s]*(?:old|ke|ka|ki)?)",
            low,
        )
        raw["age"] = int(age_match.group(1) or age_match.group(2)) if age_match else None

        # Residency
        has_nri = bool(re.search(r"\b(?:nri|non[-\s]?resident)\b", low))
        has_res = bool(re.search(r"\bresident\b", low)) and not has_nri
        if has_nri and not has_res:
            raw["is_resident"] = False
        elif has_res:
            raw["is_resident"] = True
        else:
            raw["is_resident"] = None

        # Metro
        if "non-metro" in low or "non metro" in low or any(c in low for c in NON_METRO_CITIES):
            raw["is_metro"] = False
        elif any(c in low for c in METRO_CITIES) or re.search(r"\bmetro\b", low):
            raw["is_metro"] = True
        else:
            raw["is_metro"] = None

        raw["mentions_no_deductions"] = bool(
            re.search(r"\b(?:no|zero|koi)\s*(?:other\s*)?(?:savings|deductions?|exemptions?)\b|deduction\s*nahi", low)
        )
        raw["mentions_no_rent"] = bool(
            re.search(
                r"\b(?:zero|no|koi)\s*(?:hra|rent)\b|own(?:ed)?\s*house|(?:rent|hra)\s*nahi|no\s*deductions?\s*or\s*hra|no\s*hra\s*or\s*(?:other\s*)?deductions?|deduction\s*ya\s*(?:rent|hra)\s*nahi",
                low,
            )
        )
        # If user explicitly says no rent / no HRA (and didn't give positive rent/hra amounts), don't prompt for HRA!
        has_hra_words = bool(re.search(r"\bhra\b|\brent\b", low))
        raw["mentions_hra_or_rent"] = has_hra_words and not (
            raw["mentions_no_rent"] and raw["hra_received"] is None and raw["rent_paid"] is None
        )

        vague = []
        if re.search(r"\bsome\s+(?:investments|80c)\b", low):
            vague.append("section_80c")
        if re.search(r"\bsome\s+home\s*loan|and\s+home\s*loan\s*interest\b", low) and raw["home_loan_interest"] is None:
            vague.append("home_loan_interest")
        raw["vague_amounts"] = vague

        return _validate_and_build_result(text, raw)


class GeminiNLParser:
    """Gemini-powered natural-language extractor paired with deterministic validation."""

    def __init__(self, client: GeminiClient | None = None) -> None:
        self.client = client or GeminiClient()

    def parse(self, text: str) -> tuple[ParsedQueryResult, LLMCallMetrics]:
        prompt = f"User description:\n{text}\n\nExtract the JSON object strictly following the schema."
        raw, metrics = self.client.generate_json(
            prompt=prompt,
            system_instruction=_EXTRACTION_SYSTEM_PROMPT,
            temperature=0.0,
        )
        return _validate_and_build_result(text, raw), metrics


def parse_tax_query(text: str, use_llm: bool = True, client: GeminiClient | None = None) -> ParsedQueryResult:
    """Parse a plain-language tax query into structured TaxInput or clarification questions."""
    if use_llm:
        res, _ = GeminiNLParser(client=client).parse(text)
        return res
    return DeterministicNLParser().parse(text)
