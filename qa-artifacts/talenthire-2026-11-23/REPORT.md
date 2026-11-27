# TalentHire QA follow-up

The follow-up covers the 25 findings in the [22 November combined report](../talenthire-2026-11-22/COMBINED-REPORT.md). The browser runs used Playwright 1.65.1 and Chromium against the production Next.js image, FastAPI, the job worker, and PostgreSQL with pgvector. Both workspaces used synthetic vacancies and CVs with separate Docker volumes.

The walkthrough drove the normal recruiter screens from vacancy creation through approved criteria, uploads, profile review, indexing, ranking, comparison, and historical evaluation. It also exercised all eight criteria strategies, manual shortlisting, candidate removal, vacancy reopening, settings probes, source downloads, keyboard focus, and mobile navigation. API reads inspected saved state. One setup step seeded the 101-applicant vacancy. The transport checks selectively interrupted the specified requests.

## Finding-by-finding verification

| Finding | Verification |
|---|---|
| TH-01 | The standard Compose web build completed the Next.js TypeScript phase and launched. [Build log](production-build.log) |
| TH-02 | Approval from the stale browser tab returned 409. Reload showed the newer saved draft, which could then be approved. [Stale approval](evidence/03-stale-approval.png) |
| TH-03 | Saving criteria preserved typed, unsaved description text. The description saved separately. [Independent editing](evidence/02-independent-editors.png) |
| TH-04 | Creating and attaching from a stale tab failed after another tab closed the vacancy. The second vacancy’s candidate selector contained only the existing candidate. [Browser observations](evidence/observations.json) |
| TH-05 | An unsaved name change disabled approval. Saving the correction and approving preserved the new name after reload. [Unsaved profile change](evidence/12-unsaved-profile-name.png) |
| TH-06 | Saving a Python description immediately marked the prior SQL proposal outdated and disabled both copy actions. An outdated copy already in the editor blocked approval until removed. Regeneration returned a usable Python proposal. [Outdated suggestions](evidence/09-stale-suggestions.png) |
| TH-07 | Accepted and rejected receipts remained visible after leaving the vacancy, returning, and reloading. The accepted row showed its completed extraction. [Stored receipts](evidence/10-stored-mixed-batch-receipts.png) |
| TH-08 | Enter opened applicant details and moved focus inside. Tab and Shift+Tab stayed inside. Escape closed it and returned focus to the trigger. [Keyboard dialog](evidence/05-keyboard-dialog.png) |
| TH-09 | A failed-index row showed an actionable retry. Clicking it called the real retry endpoint, the reconcile job completed, and the row returned to its ready state. The failed display state was induced in the list response. Real failed-index recovery also ran in the API integration suite. [Browser observations](evidence/observations.json) |
| TH-10 | The backend committed a batch before Playwright dropped its response. Retrying reused the same batch ID and receipts and left one application. A later intentional upload of the same file produced a distinct application. Concurrent retries also passed the database integration test. [Network observations](evidence/observations.json) |
| TH-11 | Blocking only the profile read showed a load error with a retry. Restoring transport and retrying opened the existing draft. [Profile recovery](evidence/11-profile-load-recovery.png) |
| TH-12 | Dashboard, AI settings, and the populated vacancy measured 320 CSS pixels for viewport, document width, and document scroll width. The applicant table scrolled inside its container and its Details button opened by touch. [Mobile dashboard](evidence/18-mobile-dashboard.png) · [Mobile vacancy](evidence/18-mobile-vacancy.png) |
| TH-13 | Empty and whitespace-only manual reviews could not be submitted. A note, shortlist, and subsequent decision change all saved and appeared in history. [Browser observations](evidence/observations.json) |
| TH-14 | Both upload receipt links preserved the vacancy context. Direct candidate navigation labeled the return link “Back to vacancies.” [Browser observations](evidence/observations.json) |
| TH-15 | A missing vacancy and a deleted candidate displayed a definitive unavailable message after the loading phase ended. [Browser observations](evidence/observations.json) |
| TH-16 | Clearing the language-model configuration required confirmation and reset provider and model fields immediately. Reload showed the same cleared state. [Cleared form](evidence/08-cleared-settings.png) |
| TH-17 | A blocked history read displayed an error alongside a successful note save. The explicit retry recovered the stored note. [Review recovery](evidence/06-note-saved-history-error.png) |
| TH-18 | Select all marked the header mixed and selected exactly 100 of 101 applicants. Clicking the header again cleared the selection. Clear selection also worked. [Selection limit](evidence/17-selection-cap.png) |
| TH-19 | A duration of 2.5 years set 30 months. Replacing it with 2.3 blocked both save and approval. Editing the months directly cleared the invalid years and approved the intended value. [Duration validation](evidence/04-invalid-duration.png) |
| TH-20 | The vacancy showed the language-model prerequisite before file selection. A disallowed upload explained that the synthetic workspace accepts bundled CVs. [Setup notice](evidence/01-upload-prerequisite.png) · [Rejection receipt](evidence/10-stored-mixed-batch-receipts.png) |
| TH-21 | Canceling the close confirmation kept the role open. Confirming closed it and disabled ingestion. Reopening restored candidate actions. [Reopened vacancy](evidence/07-reopened-vacancy.png) |

The earlier live attempt exposed two additional conditions. The language model exhausted its output budget on reasoning and sometimes returned only a skill name as a citation. The extraction adapter now rejects truncated answers and allows a larger bounded response. The app retains the surrounding source sentence or line when a skill citation can be verified against its CV block.

## Live provider results

The Custom language model `deepseek-v4-1-flash-1017` generated both criteria as **Skill in context**. The browser approved them at 50 points each, ingested the two original synthetic PDFs, confirmed their claims, approved both profiles, and submitted a batch evaluation. NVIDIA `nvidia/nemotron-3.5-embed-8b` indexed both profiles. The Playwright run also uploaded a separate synthetic DOCX and verified its extracted source excerpt.

| Finding | Verification |
|---|---|
| LIVE-01 | Mira’s work excerpts earned full credit for Python and automated testing. PostgreSQL stored four 4,096-dimensional vectors for Mira and six for Noah. [Vector verification](evidence/live-vector-verification.txt) |
| LIVE-02 | Both proposals used `skill_context`. Noah’s automated testing listing earned partial credit with `claim_without_context`. [Proposals](evidence/live-01-suggestions.png) · [Comparison](evidence/live-05-comparison.png) |
| LIVE-03 | Noah’s Python criterion displayed his own work sentence about implementing Python workers. A separate synthetic check confirmed that similarity-only excerpts explain their limited relevance and zero points. [Noah’s Python evidence](evidence/live-04-evidence-noah.png) · [Similarity-only evidence](evidence/13-semantic-review-label.png) |
| LIVE-04 | Both submitted jobs finished and moved the applicants to current ranking. Their completed rows showed no queued receipt. Ranking persisted after reload. [Current ranking](evidence/live-03-current-ranked.png) |

| Applicant | Assessed match | Demonstrated match | Evidence coverage |
|---|---:|---:|---:|
| Mira Chen | 100% | 100% | 100% |
| Noah Patel | 75% | 75% | 100% |

[Live browser observations](evidence/live-observations.json) · [Comparison](evidence/live-05-comparison.png) · [DOCX source excerpt](evidence/live-06-docx-evidence.png)

The updated scoring rules make earlier evaluation snapshots historical so recruiters can still open them and run a current evaluation. Stored upload history begins with batches submitted after the receipt migration.

## Additional checks

The final web image displayed the saved live ranking and comparison on desktop and at 320 CSS pixels. A visual review caught overlapping labels in the narrow evaluation dialog before this last build. The final browser checks verified that those labels occupy separate rows and that the comparison cards stack on mobile. [Mobile evaluation](evidence/18-mobile-applicant-detail.png) · [Mobile comparison](evidence/live-07-mobile-comparison.png) · [Rendering observations](evidence/live-render-observations.json)

- Playwright repository suite passed all 17 checks. [Suite log](playwright-suite.log)
- The API passed 541 unit tests, 149 integration tests, and the separate host-boundary check. The integration suite included backup and restore, index recovery, and concurrent upload retries. [Unit log](api-unit.log) · [Integration log](api-integration.log)
- The web app passed 108 unit tests, linting, and TypeScript checks. Generated OpenAPI contracts matched the checked-in types.

The [browser walkthrough](browser-walkthrough.cjs) records the end-to-end browser actions. The synthetic run uses the bundled SQL fixture and downloads the demo CVs through the app. The live run uses the bundled software-engineer PDFs and a synthetic DOCX produced by the repository’s document-fixture helper. Only the configured Custom and NVIDIA providers were exercised live. Mobile coverage used Chromium device emulation.
