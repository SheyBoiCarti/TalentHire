# TalentHire live-provider Playwright run

**Run date** 22 November 2026 UTC  
**Target** Running local TalentVector workspace, Chromium through Playwright 1.65.1  
**Result** Live integration completed. Four observations merit follow-up, including a scoring gap that changed the applicant order.

The run created one vacancy labeled **[SYNTHETIC QA] Live providers** and uploaded two bundled synthetic CVs. The workspace sent the synthetic inputs to its already-configured providers through the normal app workflow. Provider settings, their revisions, and the active embedding generation matched before and after. The synthetic vacancy and two attached applicants remain available for inspection. This run exercised the deployed web image. Its profile review source differs from the current working tree, so UI observations apply to that image. [Open synthetic vacancy](http://127.0.0.1:3000/vacancies/7b30edac-ab74-4948-b875-ba852f10bbbc)

## Verified workflow

| Stage | Result |
|---|---|
| Live criteria suggestion | Custom `deepseek-v4-1-flash-1017` generated three proposals with exact excerpts from the vacancy description. The suggestion job completed in about 10 seconds from submission to observed terminal state. |
| Criteria approval | Copied the Python and automated-testing proposals through the editor, set each to 50 points, and approved the snapshot. |
| Live CV extraction | The app accepted both PDFs and both extraction jobs succeeded. Completion was observed about 19 and 40 seconds after the batch submission. All excerpts on the extracted claims checked against the PDF text. |
| Profile review | Confirmed the visible employment record for Mira and the standalone automated-testing claim for Noah. Saved corrections and verified both approved profiles. The first browser pass assumed a standalone skill on each profile. A follow-up pass used Mira's cited employment record when the actual output differed. |
| NVIDIA indexing | Both profiles reached `ready` on the `nvidia/nemotron-3.5-embed-8b` generation. The database confirmed one newly stored 4,096-dimensional vector for Noah's scoreable testing claim. Mira had zero scoreable attributes and stored zero vectors. |
| Evaluation and comparison | Both applicants were ranked and compared through the browser. Both snapshots referenced the active NVIDIA generation. Ranking persisted after reload. |

The comparison completed successfully and displayed the following results.

| Synthetic applicant | Assessed match | Demonstrated match | Evidence coverage | Automated testing |
|---|---:|---:|---:|---|
| Mira Chen | — | — | 0% | Not Demonstrated, `no_evidence` |
| Noah Patel | 100% | 50% | 50% | Supported, `explicit_presence` |

[Live criteria](evidence/01-live-suggestions.png) · [Extraction receipts](evidence/03-extraction-receipts.png) · [Ranked applicants](evidence/10-both-ranked.png) · [Comparison](evidence/12-both-compared.png)

## Findings

### LIVE-01 · High · Confirmed evidence is lost between extraction and scoring

1. Request live criteria for a vacancy requiring Python services and automated testing. Copy both proposals, assign 50 points to each and approve.
2. Upload the bundled `Mira Chen.pdf`. Verify that her employment record cites first-person examples of building Python services and writing automated tests.
3. Confirm the employment claim, save the correction and approve the profile. Evaluate it and compare it with the bundled Noah profile.

**Expected** The evaluator considers the cited work, or explains why it was excluded and makes the evidence available for review.  
**Actual** The Custom model placed Mira's skills inside an employment claim. The confirmed claim stayed `unscoreable (unsupported_claim)`. The index showed **Index ready** with zero vectors, and both requirements reported `no_evidence`. Noah ranked ahead of Mira because his bare testing claim was extracted as a standalone skill. This is one observed live-model output, so a rerun can produce a different extraction shape.  
**Evidence** [Confirmed employment and citations](evidence/09-mira-employment-citations.png) · [Comparison](evidence/12-both-compared.png) · [Stored-vector verification](vector-verification.json)

### LIVE-02 · Medium · Suggested strategy drops the requirement to demonstrate work

1. Use the vacancy description from the test, which calls for writing automated tests for production features.
2. Generate live criteria and approve the **Automated testing** proposal as returned, with the desired weight.
3. Evaluate the Noah profile after verifying the source excerpt for his standalone claim.

**Expected** The proposal preserves the requirement for demonstrated work or flags the choice between skill presence and use in context.  
**Actual** The proposal used `skill_presence`. The evaluator correctly applied that configured rule and awarded full criterion points from “Skills: automated testing.” The mismatch originates in the suggested strategy.  
**Evidence** [Live proposals](evidence/01-live-suggestions.png) · [Comparison](evidence/12-both-compared.png)

### LIVE-03 · Low · Python review displays an unrelated testing excerpt

1. Evaluate Noah using the live-generated Python service development criterion.
2. Open his evaluation details and expand the Python criterion.

**Expected** The evidence shown for manual Python review helps the reviewer check Python work, or is clearly identified as an unrelated retrieval result.  
**Actual** The criterion returned **Needs Review** with reason `semantic_only`. Under its source excerpts, the UI showed only “Skills: automated testing.” The actual Python work sentence had been extracted as an employment citation and did not appear there. The semantic result did not award points.  
**Evidence** [First evaluation detail and extraction observations](browser-run.json)

### LIVE-04 · Low · Batch receipt says “Job queued” after evaluation completes

1. Submit a batch evaluation for a newly indexed profile.
2. Stay on the workspace until the profile moves to **Current ranked applicants**.

**Expected** The row shows the finished evaluation state consistently.  
**Actual** The completed Noah row showed **Completed** in the job column and **Job queued** near the action buttons after the API had already reported job success.  
**Evidence** [First job response and ranked row text](browser-run.json)

## Scope and evidence

This run exercised a fresh vacancy and two synthetic PDFs on the live providers. It did not measure model accuracy across CVs, run failure injection against the live provider accounts, or reproduce the earlier full exploratory suite. No HTTP errors, failed browser requests, or uncaught browser errors were recorded during the completed provider journey. Evidence here is scoped to the synthetic test records. [Suggestion provenance](suggestion-provenance.json) · [Browser observations](browser-run.json) · [Pair evaluation and reload verification](comparison-run.json)
