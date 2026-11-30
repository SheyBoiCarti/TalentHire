# TalentHire Prototype Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Match the current TalentHire HTML prototype across the existing recruitment workspace while preserving real workflows.

**Architecture:** Extend the current shell, shared workspace primitives and route components. Keep network and business behavior with the existing query, API and worker boundaries. Derive the reference-specific summaries from existing typed reads.

**Tech Stack:** Next.js App Router, React, TypeScript, Tailwind 4, Base UI, Lucide, TanStack Query, PDF.js, Docker Compose, Playwright.

**Spec:** `docs/frontend-redesign/prototype-design-spec.md`

## Global Constraints

- Use the supplied HTML as the source of truth for visual decisions.
- Keep the existing Next.js, React, Base UI, Tailwind and TanStack Query frontend architecture.
- Preserve the API contract, real data, validation and recruitment workflows.
- Add no application dependency and embed no prototype HTML.
- Compare real Chromium renders at 1440 × 900 and 1280 × 720 and exercise recruitment workflows against an isolated stack.

---

### Task 1 · Establish the shared visual system

**Files:** `apps/web/src/app/globals.css`, `apps/web/src/components/{app-shell,workspace-page,workspace-dialog,ui/button}.tsx`, new `apps/web/src/components/workspace-ui.tsx`.

**Interfaces:** Existing `WorkspacePage({ section, breadcrumbs, children })` and `WorkspaceDialog` remain the route and overlay entry points. Shared presentation exports `WorkspaceStatus`, `WorkspaceSearch`, `WorkspaceAvatar` and `WorkspaceScore`.

- [x] Capture the prototype routes and overlays in Chromium at both target viewports, and use the existing app screenshots plus a live isolated baseline to identify changed geometry.
- [x] Define the CSS palette from the spec and use semantic theme aliases. Set shell columns to `218px minmax(0, 1fr)`, bar to `59px`, content to `padding: 30px 34px 45px`, and section columns to `minmax(0, 1.7fr) minmax(255px, 1fr)`. Apply the 1050px and 650px changes in the spec. Add the mark, monogram, footer, and current vacancy links from active route context. Keep skip navigation and equivalent accessible names.
- [x] Use `aria-pressed` for segment controls, `aria-label` for search, `aria-hidden="true"` for decorative avatars, and a visible numeric value for every score bar. Center the Base UI dialog viewport with an 8px radius and preserve focus, Escape and mutation guards.
- [x] Run `npm --prefix apps/web run typecheck` and compare shell and focus geometry in Chromium.

### Task 2 · Restyle the dashboard and vacancy administration

**Files:** `apps/web/src/components/dashboard-client.tsx`, `apps/web/src/lib/dashboard.ts`, `apps/web/src/app/vacancies/page.tsx`, existing `apps/web/tests/unit/dashboard.test.ts` and `apps/web/tests/e2e/{redesign,vacancies}.spec.ts` where selectors follow intentionally changed presentation.

**Interfaces:** Totals use `RankingPage.counts` and list counts use `GET /vacancies/{id}/ranking?mode=all&limit=1`, including the existing distinction between unavailable and zero.

- [x] Render Dashboard metrics with `<section aria-label="Workspace metrics" className="metric-strip">`. Arrange attention and open vacancies beside activity and setup. Keep ready-for-review links and convey partial or stale values without inventing activity. Reuse settings query and existing synthetic demo mutation.
- [x] Use `<div className="workspace-toolbar">` before the vacancy table, with segmented status filters and shared search. Keep the focused new row, delete action and incomplete-data messaging. Render applicant counts from cacheable real reads and center vacancy creation.
- [x] Run dashboard unit tests and vacancy/redesign Playwright specs. Check create, close, reopen, delete and partial dashboard reads.

### Task 3 · Match the vacancy and criteria layouts

**Files:** `apps/web/src/app/vacancies/[id]/page.tsx`, `apps/web/src/components/{criteria-editor,criteria-suggestions}.tsx`, existing workspace and profile Playwright specs where the form moves.

**Interfaces:** Preserve `readVacancyLocation`, `vacancyHref`, Base UI tab semantics, `VacancyDescriptionForm`, `CriteriaEditor` and the existing callbacks for async save, approve and copy.

- [x] Render heading actions above `<div className="workspace-summary">` and the underlined tabs. Place overview description and progress on the left with setup and next steps at right. Keep the edit form connected to the same revision and do not reset independent criteria drafts.
- [x] Wrap criterion summaries in a bordered list and render real `row.name`, the applicable `row.config` requirement or skill text, `row.weight`, strategy and priority. Retain editor validation, opening collapsed fields on validation errors and the focus target. Render the active snapshot as key/value rows and style suggestion and strategy dialogs in the prototype palette.
- [x] Run workspace, vacancy and profile Playwright specs. Exercise independent saves and stale reads, edits across tabs, draft approval, suggestion population and keyboard tabs.

### Task 4 · Match intake, ranking, evidence and profile

**Files:** `apps/web/src/components/{ranking-workspace,match-dialog,original-cv,upload-panel,profile-review}.tsx`, `apps/web/src/app/candidates/[id]/page.tsx`, existing `apps/web/tests/e2e/{recruiter,review,release,profile,workspace,redesign}.spec.ts` where presentation changed.

**Interfaces:** Preserve `RankingWorkspace`, `MatchDialog`, `OriginalCV`, `UploadPanel`, existing URL search, polling, and focus return.

- [x] Apply the shared search, filter, avatar, score, statuses and centered dialogs. Keep the rank column legible at both target widths and use existing messages and recovery affordances for unscored rows. Add real shortlist rationale and place compare beside ranked version text. Keep receipt, replacement, retry and manual attach/create behavior.
- [x] Give the match dialog a content-area layout on desktop with `grid-template-columns: minmax(0, .9fr) minmax(0, 1.1fr)`. Select and highlight evidence from `criterion.citations`; keep pane navigation, source fallback, editable note/shortlist/correction, and history. Keep current deep-link and Escape behavior.
- [x] Apply the same two-column structure and heading hierarchy to the profile without changing versioning, source files, linked vacancies or removals.
- [x] Run existing recruiter, review and profile Playwright paths with real synthetic PDF/DOCX uploads and worker processing.

### Task 5 · Match settings and verify the rendered release

**Files:** `apps/web/src/app/settings/page.tsx`, `apps/web/src/components/{ai-provider-form,embedding-status}.tsx`, visual evidence in `/mnt/data/talenthire-prototype-redesign/`.

**Interfaces:** Keep `/settings#language-model`, `#embedding-model`, `#system-health` and the existing settings, health and indexing queries.

- [x] Use `grid-template-columns: 180px minmax(0, 730px)` and separate provider section headings and panels. Preserve field names, consent state, model activation, connection probes, cleared-key feedback and independent health retries.
- [x] Launch the app and HTML with Playwright. Capture matching pages at both target widths. Form side-by-side images, inspect each pair, correct CSS and layout differences, and capture again. Inspect phone reflow and keyboard operation as additional regression coverage.
- [x] Run `make test-e2e`, `npm --prefix apps/web run test:unit`, `npm --prefix apps/web run lint`, `npm --prefix apps/web run typecheck`, `make contracts-check` and `npm --prefix apps/web run build`. Manually exercise the real workflow in Chromium and document any differences between design-preview data and the running application.

## Verification

The final production build passed all 33 Playwright tests and 133 web unit tests. ESLint, TypeScript, and generated OpenAPI contract verification passed. The browser walkthrough captured 34 corresponding screenshot pairs across 1440 × 900 and 1280 × 720 and exercised the real API and worker with bundled synthetic data. [Verification report](/mnt/data/talenthire-prototype-redesign/VERIFICATION.md)
