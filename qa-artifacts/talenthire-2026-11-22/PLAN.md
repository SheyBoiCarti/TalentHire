# TalentHire exploratory E2E plan

| Priority | Journey | Browser charters |
|---|---|---|
| P0 | Manual recruiting | Create vacancy without AI, edit description, validate typed criteria and weights, draft and approve, attach candidates, review and stage, reload, close vacancy. |
| P0 | Resume workflows | Download synthetic CVs, upload a mixed batch, inspect receipts and jobs, review source excerpts, correct and approve profiles, refresh, index, evaluate, compare, and inspect historical evidence. |
| P0 | Data integrity | Exercise concurrent vacancy edits, draft approval, review input changes, candidate deletion and repeated actions. Check durable state after a reload. |
| P1 | Suggestions and model settings | Toggle mock capabilities independently, verify destination-consent form resets, probe synthetic settings and connection failures, change description after suggestions, check clear and persistence. |
| P1 | Recovery and navigation | Reload and revisit nested screens, exercise missing records and read failure recovery, check close restrictions, and distinguish domain validation from unexpected errors. |
| P2 | Usability | Check narrow mobile viewports and horizontal overflow, keyboard dialog behavior, feedback, ambiguous buttons, and browser navigation. |

Execute the existing functional Playwright journey specs and independent exploratory sessions against a fresh Docker Compose project and test-only volumes. Use bundled synthetic artifacts and Mock for model-dependent journeys. Capture screenshots and selected network observations for findings. Rank by recruiter impact and distinguish deterministic defects, test limitations and UX findings.

The inspected entry points were the dashboard, the vacancy list and vacancy workspace, candidate profiles, and independent language and embedding settings. The Next.js browser client uses same-origin FastAPI endpoints. PostgreSQL holds vacancies, applications, criteria versions and profile versions. Worker jobs process extraction, indexing and evaluations asynchronously. These boundaries made revision conflicts, partial actions, job visibility and reload persistence the highest-risk exploratory paths.
