# TalentHire Frontend Redesign Design Specification

### Product direction

TalentHire is a local recruitment workspace for recruiters and hiring managers. The dashboard should take them to an open vacancy. The vacancy should take them to its applicants, criteria, or next action. Reviewing an applicant should make it easy to trace a match score to the applicable criteria and inspect the original CV passage.

- **Linear** informs the restrained navigation, consistent header and toolbar alignment, and small set of functional controls. TalentHire will use its own blue accent, type scale, labels, and layout. [Linear UI refresh](https://linear.app/changelog/2026-03-12-ui-refresh)
- **Ashby** informs the vacancy-scoped workflow and the placement of candidate evidence and recruiter decisions together. TalentHire’s decision controls are its existing notes and shortlist actions. [Ashby Application Review](https://docs.ashbyhq.com/application-review)
- **Manatal** informs the progression from job description to reviewed requirements to explained ranking, with filters beside the results they affect. TalentHire will retain its own criteria approval, scoring rules, and processing prerequisites. [Manatal AI Candidate Recommendations](https://support.manatal.com/docs/ai-candidate-recommendations)

### Audit findings

Playwright exercised all five application routes on a disposable stack built from checkout `a45b096`. The desktop walkthrough used Chromium at 1440 × 980. Phone checks used 320 × 780, with additional 390px coverage in the recruiter test. The first pass found a prebuilt image still serving the older manual evaluation workspace. The findings below use the rebuilt checkout. The browser walkthrough used bundled synthetic CVs and the real API, worker, and database. Eleven targeted repository Playwright checks also passed across ranking, profile review, criteria, settings, manual review, and upload recovery. Hosted models and a full assistive-technology audit were outside this pass.

| Screen | Observed in the running app | Preserve |
|---|---|---|
| Dashboard | A 112px masthead, large serif hero, slogan, and numbered workspace card push the actionable area below the fold on smaller screens. The populated workspace still opens on introductory copy and connection status. | System check, immediate access to manual workflows, synthetic demo entry. [Dashboard](sandbox:/mnt/data/talenthire-audit/01-dashboard.png) |
| Vacancies | The creation form occupies most of the first viewport. The vacancy list follows below it and duplicates each title link with an “Open workspace” link. Status, revision, and criteria readiness run together. | Title and description inputs, open and closed vacancies, draft and active criteria visibility. [Desktop](sandbox:/mnt/data/talenthire-audit/03-vacancies.png) · [Phone](sandbox:/mnt/data/talenthire-audit/19-vacancies-phone.png) |
| Vacancy overview and criteria | The title and top spacing delay navigation. Overview progress duplicates text elsewhere. Fully expanded criterion fieldsets push the active snapshot beneath the entire draft. The draft, suggested requirements, and active scoring inputs are hard to distinguish at a glance. | The four vacancy tabs, independent description and criteria saves, typed strategy fields, explicit activation, and immutable active snapshots. [Overview](sandbox:/mnt/data/talenthire-audit/05-overview.png) · [Active criteria](sandbox:/mnt/data/talenthire-audit/07-active-criteria.png) |
| Applicants and shortlist | The upload panel precedes results even after ranking completes. Manual intake is below the ranking. Desktop column headings are visually rendered and hidden from assistive technology. Every row repeats a filled button and a “Compare” label. Shortlist repeats the page title inside its card. The phone layout fits the viewport, but stacked controls and card padding make it slow to scan. | Automatic ranking, real processing counts, full-pool search, per-file recovery, per-vacancy shortlist, and comparison. [Applicants](sandbox:/mnt/data/talenthire-audit/10-ranked.png) · [Search](sandbox:/mnt/data/talenthire-audit/10b-search.png) · [Phone shortlist](sandbox:/mnt/data/talenthire-audit/14-shortlist-phone.png) |
| Match and comparison | The match dialog gives evidence cards, assessment details, and reviewer actions similar visual weight. Comparison uses separate candidate cards, so long explanations make the same criterion land at different vertical positions. | Desktop CV split, phone view switch, PDF text highlighting, DOCX passage fallback, and the observed focus return to the match trigger after Escape. [Cited PDF](sandbox:/mnt/data/talenthire-audit/11-evidence.png) · [Comparison](sandbox:/mnt/data/talenthire-audit/12-comparison.png) |
| Candidate profile | Permanent deletion is the first prominent action. CV links and vacancy links push the actual profile review into a collapsed lower section. | Vacancy-aware return link, original downloads, fact citations, draft correction and approval, history, and deletion recovery. [Profile](sandbox:/mnt/data/talenthire-audit/16-profile.png) |
| AI settings | Numbered headers and tall repeated panels dominate the screen. Current configuration is separated from the form by a wide gutter and appears far below the relevant controls on phones. | Independent capabilities, destination-specific consent, secret handling, synthetic connection probes, activation, clear, and indexing recovery. [Desktop](sandbox:/mnt/data/talenthire-audit/02-settings.png) · [Phone](sandbox:/mnt/data/talenthire-audit/18-settings-phone.png) |

Existing small labels using `#6e7f71` measure about 3.95:1 on the page background and 4.21:1 on the warm white surface. The sampled phone pages had no document-level horizontal overflow. Retain that reflow and address the small-text contrast and table semantics directly.

### Shared implementation contract

Next.js 16 App Router serves `/`, `/vacancies`, `/vacancies/[id]`, `/candidates/[id]`, and `/settings`. Client components use TanStack Query, generated OpenAPI types, and a same-origin `/api/v1` proxy to FastAPI. Current reusable pieces include the Base UI button, tabs and workspace dialog, the PDF.js viewer, the polling helpers, and domain-specific forms. Styling is Tailwind 4 plus global CSS and repeated literal colors. PostgreSQL, pgvector, and the worker own persistence, retrieval, and processing.

| Workflow | Existing contract to retain |
|---|---|
| Dashboard and vacancies | `GET /health`, `GET /settings`, paginated `GET /vacancies`, `POST /vacancies`, `GET/PATCH /vacancies/{id}` and the existing synthetic demo entry. Status and description edits use the current expected revision. |
| Criteria | Draft save and approve, vacancy suggestion generation and dismissal, job polling, source `description_revision`, and independent description/draft editor state. Keep all eight strategy schemas and validators. |
| Intake and ranking | Multipart upload and stored receipts, stable batch IDs on ambiguous retries, manual attach and create-and-attach, replacement/retry, and automatic rank results. Preserve the 50-file and 190 MiB client batch split, the 10 MiB per-file and 20-page PDF limits, and the PDF/DOCX allowlist. |
| Ranking and review | `GET /vacancies/{id}/ranking` owns order and pagination. It supports `top`, `all`, `shortlist`, `needs_file`, and `insufficient`. Match detail supplies versioned score, criterion states, reasons, points, citations, and document references. Reviews, application removal, and post-correction refresh retain their existing endpoints and invalidations. |
| Profiles and settings | Preserve candidate identity and links, authenticated-by-local-boundary document delivery, profile review/version behavior, deletion jobs, independent settings revisions, provider probes, and embedding reindex status and retry. |

**Visual standards**

| Element | Specification |
|---|---|
| Color | Light canvas `#F6F7F9`, surfaces `#FFFFFF`, rail `#EEF1F5`, text `#202630`, secondary text `#526071`, dividers `#DCE1E8`, control outlines `#758193`. Accent `#365B8F`, hover `#284873`, selected fill `#E8EFF8`. Use text `#236144` on `#EAF5EE` for success, `#745309` on `#FFF4D9` for warnings, and `#9A302A` on `#FCECE9` for errors. Status always includes words. |
| Type | Local system sans stack. Body 14/20, labels and metadata 12/16, section headings 16/24 at 600, page titles 24/32 at 600. Scores and counts use tabular figures. |
| Dimensions | Use `4, 8, 12, 16, 24, 32px` spacing. Radius 4px for controls and 8px for dialogs. Use 1px dividers. Default control height 32px, table headers 32px, rows at least 40px. At phone widths give interactive controls a 44px target. Reserve shadow for overlays (`0 12px 32px rgb(32 38 48 / 16%)`). |
| Interaction | Primary actions use filled accent, secondary actions use outlined or text controls. Pressed controls use selected fill plus text or position cues. Keyboard focus uses a 2px accent outline with 2px offset. Disabled actions retain contextual prerequisite copy nearby. Use existing native or Base UI controls, with 16px functional icons only where useful. |
| Layout | At ≥1024px use a 208px rail and 24px content gutters. At 768–1023px use a top navigation bar and 24px gutters. Below 768px use wrapping text navigation, 16px gutters, stacked panels, and a 20/28 page title. Use one main landmark and one H1, an active navigation state, and a skip link. Let long titles, filenames, and evidence wrap. |
| Feedback | Render initial loading in the eventual content region. Keep existing data visible during background refresh and expose a compact update status. Show errors by the failing control or region with retry where the action already supports retry or can safely refetch. Keep form values after failures. Announce meaningful transitions without repeating unchanged polling messages. |

Use the visible product name **TalentHire**. Preserve runtime package and deployment names. Use the compact light workspace throughout. Eliminate promotional headers, decorative numbering, gradients, glass effects, redundant badges, and charts. Maintain current local-first and demo distinctions.

### Screen specifications

**Dashboard `/`**

Place **Dashboard** and a primary **New vacancy** link in the header. Link to `/vacancies?create=1`. Below, render **Open vacancies** from the existing vacancy collection and show the first eight open entries in API order. Show vacancy title, criteria readiness, and draft indicator. Include **View all vacancies**. Below the list, display database status and **Check connection** in a compact **Workspace status** section. Include the existing demo action and visible synthetic mode indicator when enabled.

Use an inline initial loading state, a retryable vacancy query error independent of the health query, and a “No open vacancies” state with the creation action. Keep demo pending/failure feedback next to its action. On phones, wrap the header action and stack vacancy metadata under each title. This makes the dashboard an entry point to actual work without adding aggregate API calls.

**Vacancies `/vacancies`**

Lead with **Vacancies**, **New vacancy**, and the vacancy list. Use a table with **Vacancy**, **Status**, and **Criteria**. Link the title once. Criteria displays `Criteria needed` or `Version N active`, with `Draft pending` when applicable. Keep existing API order. Use open/closed text in the status column. Move revision metadata out of the list.

**New vacancy** expands a named form directly below the header, initially closed unless the route receives `?create=1`. Focus the title when opened. Closing the disclosure keeps unsaved values for the current page visit. Save stays on the list, announces creation, collapses the form, and moves focus to the new row link when it is available. Keep the existing required title, optional description, limits, and real validation. A query error has a retry. A create error retains input. At phone widths show title, status, and criteria in a stacked row with the same title link. The empty state explains how to open the form.

**Vacancy `/vacancies/[id]`**

Keep **Applicants** as the default tab and use the existing four-tab order. Show a **Vacancies** breadcrumb, vacancy title, and open/closed status above the tabs. Keep the selected tab’s focus and existing editing state when moving between tabs. On a missing vacancy, show a definitive unavailable state and a return link. On a transient read error, offer retry. Revision conflicts retain the current explicit reload path and never trigger a repeat write automatically.

- **Overview.** Put the job description editor first. At ≥1024px place a 280px applicant progress section to its right. Below that width, put progress after the description. Keep **Save description** and **Close vacancy** or **Reopen vacancy** in the description section’s action row. Keep the existing close confirmation and status gating. A closed vacancy continues to show descriptions, criteria, and existing results. Progress provides the existing next action, relevant counts, and a retry for its own read failure. Description save, status save, and progress each report their own outcome.
- **Criteria.** Put the draft in the main column and a 304px rail to its right with **Active criteria** followed by **Suggestions from job description**. Below 1024px stack draft, active criteria, then suggestions in reading order. Keep **Add a criterion** and the weight total at the top of the draft. Use one divided fieldset per criterion with name, priority, and weight on the first row, strategy and strategy-specific inputs below. Stack fields on phones. Keep **Save criteria draft** secondary and **Use these criteria** primary in one action row. Retain integer weights, the 100-point rule, optional zero weight, and all existing validations and revision checks. Show an explicit empty-draft instruction and an empty active snapshot. Suggestions retain generation, copying one or all, dismissal, clearing, stale states, pending and job failures. A stale proposal cannot be applied through an alternate UI path. A description edit changes suggestion freshness while the active snapshot remains in force.
- **Applicants.** Use the order shown below. **Upload CVs** and **Add a candidate manually** expand separate inline panels. Keep upload receipts accessible after the picker is collapsed, including when the vacancy is closed. Keep selection and batch plan mounted while switching vacancy tabs or closing the picker. Show selected file names and count, the batch phase, and accepted/rejected totals. File warnings describe the next action. Preserve mixed results, replacement and retry, and resume behavior after lost responses. Manual create or attach remains available when AI is unconfigured, subject to the current vacancy gates. When a language model is missing, the upload panel gives the settings link and retains the disabled state. In the synthetic workspace display bundled links inside the upload panel.
- **Shortlist.** Reuse the applicant table and search with `shortlist` mode, without the intake controls or ranking filter group. Show the latest note beneath the candidate, if returned. The empty state points to Applicants and explains how to shortlist. Removing a shortlist decision updates the list through the existing review invalidation.

```text
Vacancies / [vacancy title]               Open or Closed
Overview | Criteria | Applicants | Shortlist
-----------------------------------------------------------
Applicants             [Add a candidate manually] [Upload CVs]
[Expanded intake or upload receipts when requested]
Ranked · Processing · Needs a readable file · Other states
Criteria version in use and update notice when applicable
[Top matches | All applicants | feedback filters] [Search]
[Selected count] [Clear selection] [Compare]  when selected
□ | Rank | Candidate | Match score / status | Required gaps | Actions
                                         [Previous] 1–20 [Next]
```

The ranked table has real headers and named native checkboxes. Name opens the match. Score, when present, also opens it. **Applicant actions** exposes profile, vacancy removal, and existing diagnostics. Put rejected files in a separate recovery list within **Needs a readable file**. On phones, stack the existing row cells with visible textual labels and keep selection, candidate name, and actions visible.

Preserve the server’s descending match order, tie-break, 20-row page size, existing query scope, and search reset rules. The top view searches the full pool when text is present. Label the ordering **Ranked by match score** and omit interactive sort headers until the API supports alternative full-pool orders. Keep null scores visually distinct from `0 out of 100`. Show separate empty messages for no applicants, no ranked matches, no shortlist, and no search results. During recomputation, name the displayed and active criteria versions when they differ. Preserve the existing comparison selection cap of three and eligibility behavior, with a clear-selection action.

**Applicant match and comparison**

```text
[Candidate name]  Criteria version N                [Close]
[Shortlist / Shortlisted] [Add note]
-----------------------------------------------------------
Match breakdown                          | Original CV
Match score · N out of 100               | filename · Download
Criterion · outcome · earned / possible  | page controls
Assessment reason                        | source at cited page
Source passage link                      |
[Evaluation details]                     |
[Correct extracted detail]               |
Notes and shortlist history              |
```

At ≥1024px use a modal up to 1120px wide and 90dvh tall, split 48/52 with independently scrolling panes. Below 1024px use the existing **Match breakdown** and **Original CV** tabs. Below 768px use a full-height overlay. Keep the close, note, and shortlist actions in its header. On citation activation, open the relevant page or source block, highlight when the span can be located, and focus the source panel on narrow layouts. Keep the selected passage and PDF page when switching views. Provide loading, missing-CV, preview-failure download fallback, match retry, and independent history retry. Show pending, saved, and failed review actions inline. Preserve required reason and nonblank note validation. Correction can cause score recomputation while manual decisions and review history persist.

Use these labels consistently:

- **Match score** shows the API’s criterion-based score out of 100. **Assessment** explains the criterion outcome, earned/max points, and supporting rationale. If the API reports semantic-only evidence, explain that the related passage needs review, with the returned points and state.
- **Extracted CV facts** are the editable or approved claims in Profile Review and CV Correction. Their citations point to **Original CV**, which contains the document or extracted source passages. Keep source facts, reviewer changes, and criterion assessments identifiable through headings and labels.
- Vector similarity is a retrieval signal. No numeric similarity value is exposed by the current applicant ranking or match contract. Display only the scores and evidence those contracts supply.

Compare two or three applicants using their application IDs. At ≥768px put criteria down the left and candidates across the top, matching by `criterion_id`. For each cell show assessment state, points, reason, and the first available source excerpt. At narrower widths render each criterion followed by the selected candidates’ values in selection order. Show a loading indication, retry failed reads, and retain the existing guard against mixing criteria or scoring versions. An unavailable criterion or result displays an explicit missing state. Comparison is read-only. Notes and shortlist actions remain in applicant match.

**Candidate `/candidates/[id]`**

Use the candidate name as H1 and show the existing vacancy-aware return link. Make **Profile review** the principal section and place CV downloads and vacancy links in a 280px side rail on desktop. Stack the rail after the profile below 1024px. Keep source excerpts, draft versus approved state, correction reason, and approval and version history visible with clear subheadings. Preserve candidate name editing and guard approval when edits are unsaved. Keep permanent deletion in a distinct bottom section with the existing confirmation and job status. During deletion or deletion recovery, suppress normal profile editing as today. Show no-profile, no-CV, missing candidate, independent profile/link errors, save success, approval success, and deletion failure/resume states. The in-app PDF preview remains available in vacancy match, where the existing document blocks and citations are supplied.

**AI settings `/settings`**

Use **AI settings** as H1. Stack **Language model** and **Embedding model** as divided sections. Start each with its active status and configured provider/model summary. At ≥1024px place the form in a column up to 560px and the capability status or indexing details beside it. Below 1024px place those details in the same flow. Keep the current inputs and their ordering. Place the hosted destination and explicit consent next to the hosted control. Keep **Test connection** secondary, **Save and activate** primary, and existing confirmed clear separate. Show unconfigured, testing, test success/failure, save pending/outcome, cleared, revision conflict, and reindex states. A probe never activates a configuration. Provider changes preserve existing consent reset and secret behavior.
