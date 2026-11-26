# TalentHire Frontend Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the recruitment workflow compact, evidence-led, and consistent across all existing screens.

**Architecture:** Add one shared shell and semantic visual primitives, then restyle the existing route and feature components in place. Keep their domain logic and data ownership with the existing queries, mutations, and API contracts.

**Tech Stack:** Next.js 16, React 19, Tailwind 4, Base UI, TanStack Query, PDF.js, Vitest, Playwright.

**Spec:** `docs/frontend-redesign/design-spec.md`

### Global constraints

Preserve route URLs, generated types, backend behavior, ingestion and polling semantics, and the local workspace boundary. Apply the exact visual tokens and breakpoints in the specification. Use existing dependencies and fixtures. Keep fixture scenario data in the disposable test stack. No database migration, API change, broad component rewrite, or deployment change is required. Read the installed Next.js guidance identified by `apps/web/AGENTS.md` before editing App Router code.

### File map

Paths below are relative to `apps/web` unless otherwise noted.

| Responsibility | Files |
|---|---|
| Shell and tokens | Create `src/components/app-shell.tsx`. Modify `src/app/layout.tsx`, `src/app/globals.css`, `src/components/ui/button.tsx`, `src/components/workspace-dialog.tsx`, `src/lib/colors.ts`. |
| Dashboard and list | Modify `src/components/dashboard-client.tsx`, `src/app/vacancies/page.tsx`. |
| Vacancy overview and criteria | Modify `src/app/vacancies/[id]/page.tsx`, `src/components/criteria-editor.tsx`, `src/components/criteria-row.tsx`, `src/components/criteria-suggestions.tsx`. |
| Intake and results | Modify `src/app/vacancies/[id]/page.tsx`, `src/components/upload-panel.tsx`, `src/components/ranking-workspace.tsx`. |
| Evidence and profile | Modify `src/components/match-dialog.tsx`, `src/components/original-cv.tsx`, `src/components/cv-correction.tsx`, `src/components/profile-review.tsx`, `src/app/candidates/[id]/page.tsx`. Comparison remains in `ranking-workspace.tsx`. |
| Provider setup and worker feedback | Modify `src/app/settings/page.tsx`, `src/components/ai-provider-form.tsx`, `src/components/embedding-status.tsx`, `src/components/job-status.tsx`. |
| Verification | Create `tests/e2e/redesign.spec.ts`. Update the affected tests listed by task, `tests/e2e/ranking-helpers.ts`, and `tests/unit/components.test.ts`. |

### Phase 1 · Shared foundation

#### Task 1 · Add the shell and visual primitives

**Files:** Shell and tokens from the map, all five screen renderers for removal of duplicate mastheads/landmarks, and `tests/e2e/redesign.spec.ts`, `tests/unit/components.test.ts`.

**Interfaces:** `AppShell({ children }: { children: React.ReactNode })` owns the skip link, navigation, and `<main id="main-content">`. Preserve the exported `Button`, `buttonVariants`, `WorkspaceDialog`, and badge token interfaces. Share CSS classes for page header, section, field, table, and inline feedback.

- [x] Add a browser test that visits `/`, `/vacancies`, and `/settings`, then executes the following assertions on each. Update the unit tests for the token-backed status classes, retaining the existing status and fallback mappings.

  ```ts
  await expect(page.getByRole('main')).toHaveCount(1)
  await expect(page.getByRole('navigation', { name: 'Workspace' })
    .getByRole('link', { name: 'Dashboard' })).toBeVisible()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused()
  ```

- [ ] Run `make test-e2e ARGS="tests/e2e/redesign.spec.ts"` and `make test-unit`. Confirm the shell assertion and new token expectations fail against the baseline.
- [x] Add `AppShell` inside `Providers` in the root layout. Use `usePathname()` for active navigation. Replace route-local `<main>` elements with content wrappers and remove repeated navigation and slogan footers. Keep each route’s existing title and controls functional during the transition.
- [x] Register the spec’s CSS variables and Tailwind aliases. Set shell columns with `grid-template-columns: 208px minmax(0, 1fr)` at 1024px. Bind existing button variants, tab focus, dialogs and badge classes to tokens. Keep the CV text-layer and highlight rules intact.
- [x] Repeat the browser and unit tests. Check keyboard opening and dismissing an existing dialog and verify 320px reflow. Commit as `feat(web): establish recruitment workspace shell`.

### Phase 2 · Vacancy navigation and setup

#### Task 2 · Make Dashboard and Vacancies list-first

**Files:** Dashboard and list files, `tests/e2e/redesign.spec.ts`, `bootstrap.spec.ts`, `release.spec.ts`, `ranking-helpers.ts`.

**Depends on:** Task 1. **Consumes:** Existing `requestAll<VacancyRead>` and `['vacancies']` query identity. **Produces:** `/vacancies?create=1` and a named `Vacancy list` table.

- [x] Extend browser tests to check that **New vacancy** on the Dashboard opens the form, while visiting `/vacancies` directly leaves it collapsed. Update `createVacancy` to open the disclosure and use the new title link.

  ```ts
  await page.getByRole('link', { name: 'New vacancy' }).click()
  await expect(page.getByLabel('Vacancy title')).toBeFocused()
  await expect(page.getByRole('table', { name: 'Vacancy list' })).toBeVisible()
  ```

- [ ] Run the redesign test and confirm the baseline lacks the new entry point and table.
- [x] In `DashboardClient`, reuse the list query and derive the visible rows with `vacancies.filter(vacancy => vacancy.status === 'open').slice(0, 8)`. Keep health, settings, and synthetic demo queries independent of that query’s result.
- [x] Move the existing create form above the table into a disclosure. Read the `create` query value in a small client boundary under `Suspense` so production builds retain their expected rendering behavior. Keep the existing POST payload and invalidation. After success focus the new vacancy link once the refreshed collection contains its returned ID. Update bootstrap and release heading assertions to **Dashboard**.
- [x] Run the redesign, bootstrap, vacancy, and release browser specs. Verify the unconfigured flow still creates a vacancy, and a failed create keeps the form values. Commit as `feat(web): prioritise open vacancies and compact creation`.

#### Task 3 · Reorganise vacancy overview and criteria

**Files:** Vacancy overview and criteria files, `tests/e2e/redesign.spec.ts`, `vacancies.spec.ts`.

**Depends on:** Task 2. **Consumes:** Existing vacancy, revision, criteria and suggestion types. **Produces:** Named **Job description**, **Applicant progress**, **Criteria draft**, **Active criteria**, and **Suggestions from job description** sections.

- [x] Add the following assertions after creating a vacancy and opening Overview. Extend the existing criteria tests with a check that editing a draft leaves the active version visible.

  ```ts
  await expect(page.getByRole('form', { name: 'Vacancy description' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Applicant progress' })).toBeVisible()
  await page.getByRole('tab', { name: 'Criteria' }).click()
  await expect(page.getByRole('region', { name: 'Suggestions from job description' })).toBeVisible()
  ```

- [ ] Run the redesign and vacancy specs. Confirm at least the new suggestions region assertion fails.
- [x] Restructure the existing panels using `minmax(0,1fr) 280px` for Overview and `minmax(0,1fr) 304px` for Criteria at ≥1024px. Move suggestion rendering into the rail and retain its existing callback to populate the editor. Keep `description_revision`, editor keys, `keepMounted`, and the save and approve mutation boundaries.
- [x] Restyle criterion fieldsets and validation. Keep all strategy fields and current preparation of typed payloads. Add independent progress retry, visible mutation feedback, and the unavailable-vacancy and stale-revision states from the spec.
- [x] Run the redesign and vacancy specs again. Verify independent saves, strategy-specific controls, suggestion staleness, draft removal, and close/reopen on a real vacancy. Commit as `feat(web): organise vacancy editing and criteria activation`.

### Phase 3 · Intake and candidate review

#### Task 4 · Make applicant results the primary working view

**Files:** Intake and results files, `tests/e2e/redesign.spec.ts`, `workspace.spec.ts`, `recruiter.spec.ts`, `review.spec.ts`, `release.spec.ts`, `vacancies.spec.ts`.

**Depends on:** Task 3. **Consumes:** `useRanking`, `RankingProgress`, and the existing `UploadPanel` props. **Produces:** Named `Applicant matches` and `Shortlisted applicants` tables. Preserve the existing props and query keys.

- [x] Convert list assertions in affected specs to `getByRole('table', { name: ... })` and row queries. Add a browser assertion for the compact intake entry points and table headings with the demo ranked.

  ```ts
  const table = page.getByRole('table', { name: 'Applicant matches' })
  await expect(table.getByRole('columnheader', { name: 'Match score' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Upload CVs', exact: true })).toBeVisible()
  ```

- [ ] Run `make test-e2e ARGS="tests/e2e/workspace.spec.ts tests/e2e/recruiter.spec.ts tests/e2e/redesign.spec.ts"`. Confirm failure on the new table and entry-point assertions.
- [x] Move upload and manual attachment into the intake action row. Use controlled disclosure state and keep the upload component mounted. Keep the upload submit in the expanded panel and scope tests to that panel when using its **Upload CVs** button. Keep receipts independently reachable. Render selected filenames from the current `FileList` while preserving the existing `plan.current` for retry and reset.
- [x] Render one semantic table for each ranking view and use a responsive stacked-row presentation below 768px. Preserve native controls and accessible names. Add the clear-selection action, keep comparison capped at three, render status separately from a nullable score, and keep the existing pagination, full-pool search, recovery, and removal code.
- [x] Run the changed specs. Confirm an ambiguous response retains its batch ID, mixed receipts persist, replacement recovers a file, filters search the intended scope, Shortlist stays vacancy-scoped, and all actions remain reachable at 320px. Commit as `feat(web): organise applicant ranking and CV intake`.

#### Task 5 · Align assessment, evidence, and comparison

**Files:** `src/components/match-dialog.tsx`, `original-cv.tsx`, `cv-correction.tsx`, `ranking-workspace.tsx` in that same directory, `tests/e2e/recruiter.spec.ts`, `tests/e2e/redesign.spec.ts`.

**Depends on:** Task 4. **Consumes:** `MatchDetail`, `RankedCriterion`, `EvidenceSpan`, and the existing viewer props. **Produces:** The versioned **Match breakdown** and **Original CV** layout and criterion-aligned comparison.

- [x] Extend the demo test to require a comparison row for each criterion and keep its two-page fixture test for citation navigation and review retention.

  ```ts
  const comparison = page.getByRole('dialog', { name: 'Compare applicants' })
  await expect(comparison.getByRole('table', { name: 'Criterion comparison' })).toBeVisible()
  await expect(comparison.getByRole('columnheader', { name: 'Mira Chen' })).toBeVisible()
  ```

- [ ] Run the recruiter spec. Confirm the baseline has no criterion comparison table.
- [x] Group match UI into header actions, assessment rows, corrections, review history and CV viewer. Apply the spec’s desktop and phone modes. Keep the existing `chooseCitation` behavior, document identity, and PDF lifecycle. Refetch the individual match or history query from its error state. Expose the existing source text fallback and keep the download available.
- [x] Build the comparison rows from the selected responses using `new Map<string, RankedCriterion>()` keyed by `criterion_id`. Preserve the version mismatch guard. Render the desktop comparison table and phone criterion groups from that single mapping. Retry failed match reads independently. Keep the manual review mutation in the match dialog.
- [x] Run the recruiter and review specs. Verify selected-PDF highlight, two-page navigation, phone tab focus, note and shortlist persistence after correction, comparison limit, mixed-version blocking, and keyboard focus return. Commit as `feat(web): align match assessment with original evidence`.

#### Task 6 · Put candidate profile review first

**Files:** `src/app/candidates/[id]/page.tsx`, `src/components/profile-review.tsx`, `tests/e2e/profile.spec.ts`, `tests/e2e/review.spec.ts`, `tests/e2e/redesign.spec.ts`.

**Depends on:** Tasks 1 and 5. **Consumes:** Existing candidate, profile, links and deletion job queries. **Produces:** Visible **Profile review**, **Original CVs**, **Vacancies**, and bottom deletion sections.

- [x] In the existing profile test, open the candidate route from a real upload, remove the disclosure-opening step, and assert the review region is immediately visible.

  ```ts
  await expect(page.getByRole('region', { name: 'Profile review' })).toBeVisible()
  ```

- [ ] Run the profile spec and confirm the baseline requires opening the old disclosure.
- [x] Replace the disclosure with a named region and move CV/vacancy links into the contextual rail. Preserve `vacancy_id` handling and link destinations. Move, rather than duplicate, the permanent-delete control. Keep existing pending and resumed-deletion behavior, and route local failures to the appropriate retry.
- [x] Restyle profile attributes, source excerpts, correction and approval controls with shared tokens. Preserve unsaved-edit guards, strict correction reasons, immutable versions, and the existing `onProfileUpdated` invalidation.
- [x] Run profile and review specs. Verify no-profile rendering, draft review/approval, original download, vacancy return context, vacancy removal versus candidate deletion, and narrow reflow. Commit as `feat(web): foreground candidate profile review`.

### Phase 4 · Settings and release verification

#### Task 7 · Integrate AI settings and operation feedback

**Files:** Provider setup and worker feedback files, `tests/e2e/settings.spec.ts`, `tests/e2e/redesign.spec.ts`.

**Depends on:** Task 1. **Consumes:** Existing `SettingsRead`, provider form props, and job status data.

- [ ] Add a settings test for named sections and run it against the baseline.

  ```ts
  await page.goto('/settings')
  await expect(page.getByRole('heading', { name: 'AI settings', exact: true })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Language model' })
    .getByRole('button', { name: 'Test connection' })).toBeVisible()
  ```

- [x] Apply the spec’s section layout. For each capability, render the current configuration next to its form and attach indexing status to the embedding capability. Use the existing provider-dependent form controls and update status through the existing query key.
- [x] Preserve existing mutation payloads, probe versus activation states, consent invalidation, confirm-clear, reindex retry, and job polling. Style job errors and terminal states consistently with the other sections.
- [x] Run the settings, redesign, and workspace specs. Verify first-time setup, failed probes, changed-destination consent, independent capability changes, and that manual recruitment remains available. Commit as `feat(web): integrate provider settings and job feedback`.

#### Task 8 · Verify the complete workflow and visual system

**Files:** `tests/e2e/redesign.spec.ts` and existing test files affected by observed regressions. Use the existing Docker and Playwright configuration.

**Depends on:** Tasks 1–7.

- [x] Run `make test-e2e` against a fresh disposable test database. Keep all baseline assertions about persisted behavior. Exercise manual recruitment without AI, draft and stale criteria, batch uploads, processing and file recovery, server ranking and filters, cited PDF and DOCX fallback, corrections, comparison, shortlist and notes, candidate removal/deletion, provider settings, and reindex recovery. Use Playwright interception only in tests for transient faults such as a failed read or lost upload response.
- [x] Capture named screenshots at 1440, 1024, 768, 390, and 320px for the five routes, four vacancy tabs, upload and recovery, match split and tab views, comparison, and important state variants. Use the bundled demo and repository fixtures. Compare each screen with the specified layout and the official reference screenshots linked in the design spec. Record deviations by screen and fix them in the owning component.
- [x] Assert document-level reflow, then manually verify keyboard navigation, visible focus, dialog trapping and return, tab activation, form names, table headers, error announcements, and source navigation. Check contrast on actual surfaces and verify at 200% zoom.

  ```ts
  await page.setViewportSize({ width: 320, height: 780 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
  ```

- [x] Run `make test-unit`, `make lint`, `make contracts-check`, and `npm --prefix apps/web run build`. Confirm the full Playwright suite and production build pass, the generated contract diff is empty, and the final diff contains only the planned frontend and test changes. Commit verification additions as `test(web): verify recruitment redesign end to end`.

### Independent review and release gates

The plan review reconciled the older browser image with the current automatic-ranking checkout. It removed manual batch evaluation from the redesign scope, kept alternative global sorts out of a fixed-order API, preserved immutable active criteria alongside edits, and assigned separate recovery paths for upload retries, match reads, and review history. It also checked that the provider and profile pages are full deliverables, rather than incidental shell updates.

Release requires passing the existing and added regression coverage, screenshot review at the specified widths, a keyboard and contrast review, and an unchanged API contract. Release through the existing local build. Rollback can use the previous web image with the same database and API.

### Implementation notes

The first seven implementation tasks are committed on `frontend-redesign`. Targeted checks and fresh full-suite runs verified the implementation. The individual pre-change failure runs remain unchecked.

The candidate profile uses the current version and its linked prior approved version from the existing API. The DOCX fallback and indexing recovery were exercised in a disposable stack with a supplemental synthetic fixture manifest.

The screenshot review caught a desktop comparison-column width applied to mobile row headings and older field styles in vacancy, criteria, profile, and settings forms. The comparison headings now span the stacked row. The forms share the specified control borders, focus outline, and 44px phone targets.

The final run passed 24 Playwright tests and 676 unit tests. The production build, lint, and generated contract comparison passed. The visual review captured 73 screenshots and checked real browser zoom at 200%.
