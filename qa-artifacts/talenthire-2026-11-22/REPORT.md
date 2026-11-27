# TalentHire exploratory E2E test report

**Run date** 22 November 2026  
**Revision** `a0978f9` with the application changes already present in the working tree at test start  
**Environment** Linux Docker Compose, PostgreSQL with pgvector, FastAPI API and worker, Next.js production runtime, Playwright 1.65.1 Chromium. The app identifies itself as TalentVector in the browser.

The standard production build is blocked. Browser coverage used a disposable image built from the current source with Next.js's build-time TypeScript check disabled in the copied build configuration. This enabled runtime testing and left the standard build result intact. A preliminary development-mode run was excluded from the functional pass count because browser startup and hydration were unreliable in that setup. The 17-test result below comes from the production-runtime image. All writes, settings changes, files and deletions were confined to disposable Compose projects using synthetic data.

| Severity | Confirmed defects | UX opportunities | Suspected |
|---|---:|---:|---:|
| Critical | 1 | 0 | 0 |
| High | 2 | 0 | 0 |
| Medium | 9 | 0 | 0 |
| Low | 6 | 3 | 0 |
| **Total** | **18** | **3** | **0** |

Severity reflects release availability, durable hiring-record integrity, recoverability and recruiter impact. Cases labeled **induced** used Playwright to create a specific response or transport failure. Their observed UI behavior is confirmed under the stated condition.

## Highest-priority findings

- **TH-01 · Critical** — A TypeScript error in profile review blocks fresh production builds. [Build log](production-build.log)
- **TH-02 · High** — Approving from a stale tab replaces a newer saved criteria draft and publishes the stale version as the approved snapshot. [Playwright trace](evidence/trace-criteria-race.zip)
- **TH-03 · High** — Saving criteria resets unsaved description edits to the last saved value. [Before](evidence/02-description-before.png) · [After](evidence/02-description-after.png)

## Critical

### TH-01 · The standard production web image cannot build
**Confirmed build blocker · Deployment**

1. From the tested checkout, run `docker compose build web` or launch the documented Compose stack with `--build`.
2. Observe the TypeScript phase after Next.js compiles the application.

**Expected** The web image builds and starts through the documented command.  
**Actual** Next.js exits with TS18048 at `apps/web/src/components/profile-review.tsx:165:41` because `profile.attributes` is possibly undefined. A fresh build cannot launch the web service.  
**Evidence** [Unmodified Compose build log](production-build.log).

## High

### TH-02 · Criteria approval silently replaces a newer saved draft
**Confirmed · Criteria versions and evaluation inputs**

1. Create a vacancy and save a valid 100-point draft. Open the vacancy in two browser tabs.
2. Change the criterion name in tab B and leave its editor open. In tab A, give the same criterion a different name and save. Reload A to verify its saved value.
3. In tab B, click **Approve criteria** using its older editor state. Reload and inspect **Approved criteria**.

**Expected** Approval detects the stale editor revision and gives the recruiter a chance to inspect the newer saved draft.  
**Actual** The older editor's data overwrites the newer draft and becomes the immutable approved snapshot. Tab A's saved change is lost. As a control, stale description saves returned a conflict.  
**Evidence** [Newer saved draft](evidence/01-criteria-newer-draft.png), [stale data in approved snapshot](evidence/01-criteria-overwritten.png), [description conflict control](evidence/control-description-conflict.png).

### TH-03 · Saving criteria discards unsaved vacancy description changes
**Confirmed · Vacancy authoring**

1. Open a vacancy and type distinctive text into **Description**. Leave it unsaved.
2. Enter a valid skill criterion with weight 100 and click **Save criteria draft**.
3. Return to the description after **Draft v1** appears.

**Expected** Saving the criteria preserves text in the independent description form, or prompts before discarding it.  
**Actual** The description form silently reverts to its last persisted text. The browser showed a blank description for a vacancy without saved text. The same behavior also restored a previously saved description during retesting.  
**Evidence** [Text before saving criteria](evidence/02-description-before.png), [text after saving criteria](evidence/02-description-after.png), [observations](exploratory-observations.log).

## Medium

### TH-04 · A failed Create and attach leaves a candidate behind
**Confirmed · Candidate creation and vacancy lifecycle**

1. Open an open vacancy in two tabs. Close it in tab A.
2. In the still-open editor in tab B, enter a unique candidate name and click **Create and attach**.
3. Observe the error. Reload the closed role and check that it has no attachments. Open another vacancy and inspect its **Candidate** selector.

**Expected** A rejected combined action leaves no new candidate, or reports that the candidate was created and offers a way to complete or undo the remaining action.  
**Actual** The application reports that closed vacancies cannot accept applications. The unattached candidate is nevertheless present and selectable in another vacancy. Candidate creation returned HTTP 201 and the attachment returned HTTP 409.  
**Evidence** [Attach conflict](evidence/04-attach-conflict.png), [candidate still in selector](evidence/04-orphan-in-selector.png).

### TH-05 · Profile approval accepts an older name while a new name is still in the editor
**Confirmed · Candidate identity and profile approval**

1. Upload the bundled synthetic SQL CV and open its draft profile.
2. Edit **Display Name** and enter a correction reason. Leave claim confirmations unchanged.
3. Click **Approve profile** without clicking **Save Review as Draft**. Reload the candidate.

**Expected** Approval warns that a name edit will be discarded or requires it to be saved first, as it does for changed claim confirmations.  
**Actual** Approval stays enabled, reports success and makes the previous name immutable in that version. The entered name disappears. The retest returned to `Synthetic Candidate` after reload.  
**Evidence** [Name in editor](evidence/08-profile-name-before.png), [approved profile with previous name](evidence/08-profile-name-after.png).

### TH-06 · Outdated AI suggestions can be used and approved
**Confirmed · Job description, AI suggestions and criteria approval**

1. Enable the synthetic language model and generate criteria from a vacancy description that calls for SQL.
2. Replace that requirement with Python, explicitly remove SQL from the description and click **Save description**.
3. Observe the existing **Suggestions ready** badge. Reload, then click **Use suggestions**, followed by **Approve criteria** with the suggested SQL criterion weighted at 100.

**Expected** The description save immediately marks the suggestions as outdated. Copying an outdated suggestion requires regeneration or an explicit acknowledgment.  
**Actual** The stale indicator does not appear immediately after save. After reload the warning appears, while **Use suggestions** remains enabled. The old SQL proposal becomes approved through the ordinary action.  
**Evidence** [Ready badge after save](evidence/10-suggestion-immediate.png), [stale warning with copy enabled](evidence/10-suggestion-stale-copy.png), [approved SQL](evidence/10-stale-approved.png).

### TH-07 · CV batch receipts disappear when the recruiter leaves the vacancy
**Confirmed · CV ingestion and reconciliation**

1. With Mock enabled, upload one allowed synthetic PDF and one disallowed file in the same batch.
2. Wait for both receipts and successful extraction for the accepted file. Open **Review profile**, then use **Back to vacancy**.
3. Check the upload section, then reload.

**Expected** The recruiter can return to receipt and extraction history for the batch, especially to learn which file was rejected.  
**Actual** Returning to the vacancy removes both receipts and their status detail. The accepted candidate remains attached. The rejected file and its reason are no longer visible.  
**Evidence** [Mixed receipts](evidence/06-mixed-receipt.png), [upload section after return](evidence/06-receipt-lost.png).

### TH-08 · The applicant details dialog opens with focus outside it
**Confirmed · Keyboard access to evaluation and review**

1. On a vacancy with an applicant, focus the applicant's **Details** button.
2. Open it with Enter. Press Tab once while the dialog is open.

**Expected** Focus moves into the modal and Tab stays inside it until it closes.  
**Actual** Focus remains on the background trigger and the first Tab enters another underlying applicant control while the dialog is open. Escape still closes the dialog.  
**Evidence** [Focused background behind dialog](evidence/16-dialog-focus-outside.png), [focus observations](exploratory-observations.log).

### TH-09 · Retry for a failed index opens a missing page
**Confirmed under induced index state · Indexing recovery**

1. On a vacancy with an application, use Playwright to set its application-list response's `index_status` to `failed`. Leave routing for other requests unchanged.
2. Click the row's **Retry** link.

**Expected** Retry opens a working reindex control or starts a supported retry.  
**Actual** It navigates to `/settings/reindex` and displays the application’s 404 page. This test verifies the real link destination with the failed row rendered.  
**Evidence** [Failed row and Retry link](evidence/21-index-retry-link.png), [404 after click](evidence/21-index-retry-404.png).

### TH-10 · A retry after a lost upload response creates duplicate applicants
**Confirmed under induced transport loss · CV retry and candidate identity**

1. Upload an allowed synthetic PDF. Use Playwright to let the first POST reach the backend, capture the accepted response and drop delivery of that response to the browser.
2. Observe the upload error and retry with the still-selected file. Reload the vacancy.

**Expected** The workspace indicates that the outcome of the first request is unknown and helps the recruiter verify or safely retry it.  
**Actual** The UI shows a generic connection failure. Retrying creates a second candidate and application for the same file. Both remain after reload. This is a retry-recovery case. Separate intentional uploads with the same filename are allowed by design.  
**Evidence** [Browser error](evidence/18-lost-upload-response.png), [two attachments after retry](evidence/18-duplicate-on-retry.png), [first accepted response and browser failure](network-observations.json).

### TH-11 · Profile read failures look like missing profiles
**Confirmed under induced transport failure · CV review recovery**

1. Upload an allowed synthetic PDF and wait for extraction to succeed.
2. Block only the candidate's profile GET in Playwright, then open **Review profile**. Wait for the profile query to finish retrying.
3. Restore the request and reload.

**Expected** A failed read is identified as an error and has a recovery path.  
**Actual** The page says **No profile available**, with no error or retry control. After the request is restored, reloading shows the existing draft and CV evidence.  
**Evidence** [Missing-profile message during failed read](evidence/20-profile-read-failure.png), [network observations](network-observations.json).

### TH-12 · Narrow layouts overflow the mobile viewport
**Confirmed · Mobile dashboard and vacancy workspace**

1. Open the dashboard in a 320 CSS-pixel emulated Chromium mobile viewport.
2. Open a vacancy with an attached applicant. Check the header and applicant workspace at the same size.

**Expected** The shell fits the device width at its initial scale. Wide tables scroll inside their containers.  
**Actual** At a device and layout width of 320 CSS pixels, the page scroll width was 475 CSS pixels on the dashboard and 385 on the vacancy. The header navigation runs past the visible edge. Separate horizontal scrolling is needed to reach the applicant table actions.  
**Evidence** [Mobile dashboard](evidence/13-mobile-dashboard.png), [mobile vacancy](evidence/13-mobile-vacancy.png), [applicant workspace](evidence/13-mobile-applicants.png), [viewport measurements](exploratory-observations.log).

## Low

### TH-13 · A blank manual review creates an empty audit entry
**Confirmed · Review audit history**

1. Attach a manual candidate and open applicant **Details**.
2. Leave **Note only** selected and the note blank. Click **Save decision & note**.

**Expected** The button requires a note or decision change.  
**Actual** The application reports success and appends an empty **Note** entry to the review history.  
**Evidence** [Empty review history entry](evidence/11-empty-review.png), [review write](network-observations.json).

### TH-14 · “Back to vacancy” can return to the vacancy list
**Confirmed · Candidate navigation**

1. Upload a CV in a vacancy and click **View candidate** from its receipt.
2. Click **Back to vacancy**.

**Expected** The link returns to the vacancy from which the candidate was opened, or its label identifies the list.  
**Actual** **View candidate** omits the vacancy context, so the link goes to `/vacancies`. **Review profile** in the same receipt preserves the workspace context.  
**Evidence** [Candidate header](evidence/07-no-vacancy-context.png), [two link destinations](exploratory-observations.log).

### TH-15 · Missing records display loading and error at the same time
**Confirmed · Missing vacancy and candidate pages**

1. Open a nonexistent vacancy ID. Separately, remove a synthetic candidate and revisit its former URL.
2. Wait for the unavailable message.

**Expected** The loading state ends when the request returns a definitive result.  
**Actual** The page continues to say it is loading the record while also reporting that the record is unavailable.  
**Evidence** [Missing vacancy](evidence/12-missing-vacancy.png), [removed candidate URL](evidence/12-deleted-contradictory-loading.png).

### TH-16 · Clearing AI settings leaves the old values in the form
**UX opportunity · Provider settings**

1. Configure Mock for the language model. Click **Clear key**.
2. Compare the form with **Current configuration**, then reload.

**Expected** The destructive action describes its full effect and the form makes clear whether it contains an inactive draft or the current configuration.  
**Actual** **Clear key** clears the entire capability, even for Mock which has no key. The form still shows Mock and its model while the configuration panel says no provider is configured. The form resets on reload.  
**Evidence** [Cleared configuration beside populated controls](evidence/14-clear-provider.png).

### TH-17 · Review history transport failures are silent
**Confirmed under induced transport failure · Manual review history**

1. Open applicant **Details** while Playwright blocks only the review-history GET.
2. Save a note. Wait for history retries. Restore the request and reopen **Details**.

**Expected** The history area identifies its read failure and offers retry, alongside the successful save message.  
**Actual** The form says **Review recorded** and the history area is absent. The note appears after the transport recovers and the dialog is reopened.  
**Evidence** [Successful write with no history or error](evidence/17-review-history-transport.png), [network observations](network-observations.json).

### TH-18 · Select-all stops at 100 without a partial-selection state
**Confirmed · Applicant batch actions**

1. Open a role containing 101 unassessed applicants. Click that section's **Select all** checkbox.
2. Click the header checkbox again.

**Expected** The interface communicates the cap and shows a partial selection. A second action clears the selected group or offers a visible clear action.  
**Actual** Exactly 100 rows are selected. The workspace summary shows the limit, while the header is unchecked and gives no partial-selection indication. A second click leaves the same 100 selected.  
**Evidence** [Selection state](evidence/19-selection-cap.png), [browser measurements](exploratory-observations.log).

### TH-19 · The duration editor can approve an older value while showing a validation error
**Confirmed · Experience criteria**

1. Add a total-work-experience criterion. Enter `2.5` in **years (optional)** and verify that **minimum months** becomes 30.
2. Replace the years with `2.3`, which the editor flags as not representable in whole months. Click **Approve criteria**.

**Expected** Approval blocks on the visible invalid entry or clearly identifies the unchanged whole-month value that will be approved.  
**Actual** Approval proceeds while the error is visible. The snapshot uses the previous value, 30 months.  
**Evidence** [Conflicting input and error](evidence/22-duration-conflict.png), [approved 30 months](evidence/22-duration-approved.png).

### TH-20 · Upload setup and rejection messages offer little guidance
**UX opportunity · Upload setup and validation**

1. With the language model unconfigured, select an otherwise valid CV and click **Upload CVs**.
2. Enable Mock, return, and upload a disallowed file in the synthetic workspace.

**Expected** The upload section explains the language-model prerequisite before submission and gives a readable rejection reason for the file.  
**Actual** The upload control accepts the selection and errors only on submit with **LLM capability is not configured**. A disallowed file displays `demo_file_not_allowed` without explaining which files the demo accepts in that receipt.  
**Evidence** [Configuration error at upload](evidence/05-upload-no-llm.png), [raw rejection code](evidence/06-mixed-receipt.png).

### TH-21 · Closing a vacancy is easy to trigger and has no visible undo
**UX opportunity · Vacancy lifecycle**

1. Open an active vacancy and click **Close vacancy** once.
2. Inspect the closed workspace and the vacancy list.

**Expected** A consequential status change has a confirmation or a visible way to reverse it.  
**Actual** The vacancy closes immediately. The workspace disables adding applications and CV uploads, and it has no visible reopen control. The unconfigured-AI notice still says candidate linking and criteria approval are available.  
**Evidence** [Closed workspace controls](evidence/03-closed-controls.png).

## Coverage and controls

**17 of 17 repository Playwright tests passed** on the isolated production-runtime image. **14 exploratory charters completed** across initial runs and retests. Incomplete harness attempts were rerun with narrowed locators and, where necessary, uniquely identified new vacancies. The test plan, suite results and browser observations are attached. [Plan](PLAN.md) · [Suite output](playwright-suite.log) · [Exploratory observations](exploratory-observations.log)

| Area | What the browser run exercised |
|---|---|
| Startup and manual recruiting | Dashboard health, worker heartbeat, unconfigured startup, vacancy creation and edits, invalid criteria weights, typed experience and certification, active and optional weights, draft and immutable approval, attachment, close, concurrent tabs, and reload persistence. |
| Candidate workflows | Mixed synthetic PDF batch, extraction and citations, successful correction and approval, unsaved profile inputs, repeat uploads, manual shortlist and notes, duplicate attach behavior, and cancellation and confirmation of candidate removal across two vacancies. |
| Candidate evaluation | Indexed profiles, individual and batch evaluation, three ranked applicants with distinct evidence outcomes, compatible comparison and refusal of incompatible comparison, historical snapshots after settings or profile changes, historical source document download, and re-evaluation after profile reapproval. |
| Settings and errors | Independent Mock activation, consent reset controls, unsuccessful connection probe, settings clear and reload, a disconnected settings read followed by Retry, missing records, a dropped response after a committed upload, and targeted read interruptions. |
| Navigation and UI | Link context and return behavior, modal Escape and keyboard focus, a 320-pixel mobile viewport, table overflow, pagination across multiple API pages, and selection behavior at 101 candidates. |

The browser recorded no uncaught JavaScript page errors. Console errors and failed requests aligned with deliberately exercised transport failures, expected missing records, and the stale or unavailable actions described above. An HTTP 202 acceptance followed by a connection failure in the browser was captured independently in the upload retry scenario. The network file contains synthetic requests and app error codes. [Network observations](network-observations.json)

## Follow-up provider check

After the exploratory run, a read-only check of the running workspace reported the saved Custom language model (`deepseek-v4-1-flash-1017`) and NVIDIA embedding model (`nvidia/nemotron-3.5-embed-8b`) as ready, with a key stored for each. A subsequent Playwright run verified live suggestions, CV extraction, NVIDIA indexing, evaluation, and comparison on two synthetic CVs. It also found a scoring gap when extracted skills were stored only within employment records. [Live-provider report](live-provider/REPORT.md)

## Coverage gaps

- Chromium was the only browser. Mobile coverage used emulation. Firefox, WebKit, real devices, assistive technology and a full accessibility audit were outside this run.
- CV coverage used bundled synthetic PDFs. DOCX parsing, scanned and encrypted PDFs, and large real documents were untested. A demo allowlist rejection is distinct from a parser rejection.
- Mock providers handled AI-dependent paths. Live hosted and Ollama inference, model fidelity on real CVs, and a provider-caused index failure were unverified. The failed-index recovery link was exercised with an induced failed row.
- The 101-candidate charter tested selection and pagination behavior. It did not load-test scoring or concurrent multi-user throughput. Backup, restore, long-running worker interruption and upgrade migration from existing data were untested.
- The standard production build failed before launch. Runtime results apply to the disposable browser-test build described above.

The tested application source and pre-existing worktree changes were preserved. Report files and screenshots are in this QA artifact directory.

Selected Playwright traces preserve click, DOM and network context for the highest-impact browser findings. [Stale approval](evidence/trace-criteria-race.zip) · [Description reset](evidence/trace-description-and-validation.zip) · [Partial candidate creation](evidence/trace-closed-and-orphan.zip) · [Duplicate upload retry](evidence/trace-upload-response-lost.zip)
