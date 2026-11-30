# TalentHire prototype design specification

The visual reference is [TalentHire-prototype.html](/home/ubuntu/TalentHire-prototype.html), SHA-256 `eb343ea4e6d24e8dc539b42c5ded42a163b933c5795f908fc2cdcc54adbb6f60`. This is a new reference for the existing frontend on `frontend-redesign` at `892b018`. The V3 specification and implementation notes document the previous redesign.

## Investigation

The HTML contains a single CSS stylesheet, inline outline SVG paths, and a hash-driven renderer for Dashboard, Vacancies, Overview, Criteria, Applicants, Shortlist, Match review, Candidate profile and AI settings. It also renders centered dialogs for vacancy creation, upload, manual intake, editing a criterion, suggesting criteria, the scoring guide, comparison, notes, shortlist rationale and correction. The prototype updates filters and table selection locally, opens panels with explicit controls, highlights a selected passage and dismisses dialogs with Escape. The prototype uses fixed sample values and its buttons simulate writes.

The application uses Next.js App Router, React, Tailwind 4, Base UI controls, Lucide, TanStack Query and PDF.js. Five page routes render dashboard, vacancy list, vacancy tabs, candidate detail and settings. The current match deep link is a vacancy URL with an application query parameter. Typed reads and mutations pass through the local same-origin API proxy to FastAPI, PostgreSQL and the worker. The current implementation has a 210px gray rail, a 52px section header, charcoal actions, denser tabs and metrics with gray labels. Several screens place headings inside cards, use dense action panels or put primary actions below the tabs. The current match opens a framed dialog with independently scrolling panes. These differences warrant structural presentation changes in addition to token updates.

## Visual system

| Role | Reference |
| --- | --- |
| Main text and muted text | `#20252a` and `#69717b` |
| Paper, secondary canvas and sidebar | `#fff`, `#f7f8f9` and `#f2f3f5` |
| Borders, field outlines and row dividers | `#e0e3e5`, `#d7dbe0` and `#e9ebed` |
| Primary, primary hover and selected background | `#344c87`, `#273b6f` and `#e9edf7` |
| Positive, attention and destructive text | `#34654d`, `#946023` and `#a13e3e` |
| Header and table surface, hover and segmentation | `#f6f7f8`, `#f8f9fb` and `#f1f3f5` |
| Evidence selection, source backdrop and highlight | `#f2f5fa`, `#edeff2` and `#e3eaf9` |
| Main typography | Inter, Apple/Blink system fonts, Segoe UI, sans-serif. 13px/1.5 body, 29px/1.2 title with -1px tracking, 17px section headings, 14px subheadings, 11–12px metadata, tabular figures |
| Controls | 5px radius, 7px × 12px default button padding, 9px × 10px field padding, 17px outline icons with 1.6 stroke, full-width blue focus outline |
| Desktop layout | 218px sidebar, 59px sticky bar with 30px horizontal inset, centered 1500px maximum main width with 34px horizontal inset and 30px top inset, 25px below the page heading |
| Section layout | 1.7:1 columns with 32px gap, section heading above the surface with 12px separation, 17px × 19px panel inset, 30px between sections |
| Data views | Four bordered strip metrics with 28px figures, segmented filters and compact search, 11px table headings, 13px × 14px data cell padding, blue 58px × 5px score tracks, 29px initial avatars |
| Dialogs | Centered 760px maximum with 8px corners, 90vh maximum height, 24px viewport inset, slate overlay, distinct bordered header and footer |
| Narrow widths | At 1050px shrink rail to 180px and collapse section/setting columns. At 650px use the 55px labeled-for-assistive-technology rail, 15px content inset and 2×2 metrics. Keep 44px touch controls, stack data rows, and retain the existing match pane switch where desktop panes no longer fit. |

## Screen mapping

| Reference | Implementation and data |
| --- | --- |
| Shell | Blue T mark, recruitment links, optional current vacancy links, footer settings and Local workspace. Build route breadcrumbs and contextual links from real IDs and the URL. Render the TH workspace monogram. Preview branding and help describe the static HTML only. |
| Dashboard | Use a four-column metric strip followed by needs-attention rows and an open vacancies table on the left, recent activity and workspace setup on the right. Preserve review links, refresh, empty onboarding and the demo entry. Use loaded ranking counts, shortlist totals, timestamps and actual settings. Label the count of ready items by its top-match scope and retain ranked and processing information. |
| Vacancies | Move the filters and search above the table, and add an applicants column sourced from the existing ranking API. Keep delete accessible per row, draft indicators, creation success, focus, and loading/error handling. Center the real creation form. |
| Vacancy overview | Put the status, active version, applicant total and creation date over the tabs. Lead with the real job description, then applicant metrics. Show evaluation setup and next steps at right. Edit description and vacancy status through the existing revision-aware form. Keep destructive actions reachable. |
| Criteria | Render numbered rows with text, priority tag, weight, edit action and add-criterion footer. Show active version and weights at right, and use the blue notice for draft semantics. Keep the strategy guide, revision checks, suggestion jobs and eight existing strategies. Draft controls may require an auxiliary toolbar or validation area for the real application. |
| Applicants and shortlist | Use header-level intake, segmented filters, search and compare above the table. Use initials, CV filename when present, score, gaps, review status and an accessible review action. Use actual comparison selections and rationale. The applicant list API provides gaps and score but has no criteria-met summary. Show criterion outcomes using the match response. Retain upload receipts, selection limits, filters, pagination, recovery and applicant actions. |
| Match review | Use the page-like header and bordered 45:55 assessment / original CV split. Preserve the existing dialog lifecycle and deep links, evidenced assessment, highlights, notes, shortlist controls, corrections, and independent errors and reloads. Use the actual PDF or DOCX source and real criterion counts. |
| Profiles | Place profile review on the left and source CVs and linked vacancies at right. Use existing drafts, extracted facts, approvals and history. Keep deletion and download access. |
| Settings | Use a 180px settings section navigation and 730px form column on desktop. Place status near section headings, then a panel for each provider and an independent health panel. Preserve provider-specific fields, hosted consent, test versus activate, clear and index recovery. |

## Implementation contract

- Use the supplied HTML as the source of truth for visual decisions.
- Keep the existing Next.js, React, Base UI, Tailwind and TanStack Query frontend architecture.
- Preserve the API contract, real data, validation and recruitment workflows.
- Add no application dependency and embed no prototype HTML.
- Compare real Chromium renders at 1440 × 900 and 1280 × 720 and exercise recruitment workflows against an isolated stack.

Run the real synthetic demo and a manual vacancy to capture populated and empty states. Compare the two sources at the same viewport and record intentional differences caused by real data or product behavior. Verify keyboard, search, draft activation, uploads and recovery, evidence and comparisons, notes and shortlist, profiles, model configuration and health. Existing provider and document semantics govern all UI decisions.
