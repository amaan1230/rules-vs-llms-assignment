# AI usage

## Tools and what they were used for

| Tool | Used for |
|---|---|
| Google Antigravity (Gemini agent) | Reading the brief into a requirement checklist; first draft of the Project A rules engine, test-case generator, parser and benchmark runner; extracting the ITD calculator script (`itdcalc.js`) from the e-Filing portal and the Node harness that runs it. |
| Claude Code (Claude Opus) | Auditing that first draft; the ITD-oracle verification of all cases and the differential fuzz tests; Task 5 law-change experiment; held-out parser set; all of Project B (fetcher, profiler, injector, three detector families, hybrid pipeline); `run_all.py`, the report renderer and these documents. |
| Gemini 3.5 Flash-Lite (free tier, via API) | Inside the product, not for writing it: the LLM-at-query-time tax engine, the one-time rule compiler, the plain-language extractor, the batch reviewer and the hybrid pipeline's adjudicator. (Gemini 2.5 Flash, the original choice, is closed to new API users; 3.5 Flash-Lite is the listed free-tier replacement.) |

Every AI-written line was reviewed, run and tested. The checks below are what caught the AI's mistakes.

## Where the AI was wrong, and how it was caught

**1. The test suite graded itself (the important one).** The AI-generated `test_cases.json` took its
"expected" tax from the same rules engine it was testing, so 250/250 proved nothing. *Caught by* reading the
generator script (`build_project_a_data.py`): `expected` was `engine.compare(input)`. *Fixed by*
running every case through the Income Tax Department's own calculator code (`project_a/data/verify_with_itd.py`).
Salary-head inputs to that calculator come from an independently written function, not from the engine.

**2. Surcharge was rounded, the official calculator truncates.** The engine used half-up rounding
for surcharge. The ITD script uses `parseInt` (truncation). The 250 cases never produced a fractional
surcharge, so everything passed. *Caught by* a differential fuzz test (3,000 random inputs: engine vs
LLM-compiled module vs ITD calculator). Re. 1 differences appeared on about half of all surcharge cases. Pinned with a
hand-worked regression test (`test_surcharge_is_truncated_not_rounded`).

**3. LLM-compiled code used banker's rounding.** Gemini's compiled HRA code called
`Decimal.quantize(Decimal("1"))`, whose default is `ROUND_HALF_EVEN`: 10% of 13,67,085 became 1,36,708
instead of 1,36,709. Same fuzz test, 27 Re. 1 differences in 6,000 inputs. Fixed in the reviewed module, with a comment.

**4. An AI "thinking aloud" leaked into the statute text.** The rule text sent to the LLM engine
contained "*...Resident, wait: under Sec 80D senior citizen Rs. 50,000 applies to age >= 60*". It also
claimed Sec 288A rounding of taxable income, which neither the engine nor the official calculator applies.
*Caught by* reading the prompt material line by line. It matters because the LLM engine treats that text as law.

**5. A parser that only knew its own exam.** The regex parser scored 50/50 on the descriptions it was
written against. *Caught by* writing 20 new descriptions after the fact and not tuning on them: 7/20, with
4 guesses where it should have asked and 2 silently wrong numbers ("50 hazaar" read as Rs. 50).

**6. A wrong claim of my own, corrected before it shipped.** While reading the minified ITD script I
concluded that it applies surcharge marginal relief only at Rs. 50 lakh, and drafted a "known deviation
of the official calculator" note. The fuzz test then showed 0 differences at the 1 Cr / 2 Cr / 5 Cr
thresholds: the function I had read belonged to a different calculator path. The claim was deleted.
Lesson: an AI-read reference is a hypothesis until a test runs it.
