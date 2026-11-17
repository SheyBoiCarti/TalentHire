# TalentVector

TalentVector is a planned single-user, local-first recruitment assistant. Recruiters approve vacancy requirements, review claims extracted from CVs, and compare evidence-backed evaluations. AI helps extract and retrieve evidence; deterministic rules calculate scores. Hiring decisions, shortlists and notes remain under recruiter control.

## Current status

Phase 0 (T001: inventory and approve baseline) is complete. There is no runnable application, Compose stack, dependency manifest or test harness yet. Architecture documents, implementation plans and phase reports are maintained locally under `docs/` and intentionally excluded from Git. Only this root README is committed at this stage.

Phase 1 will create the runnable foundation. Its intended startup is `docker compose up --build`, then `http://localhost:3000`; this command is **not available yet**. Normal startup and manual vacancy work will require no TalentVector account, API key, downloaded model, GPU, paid service or `.env` edits. Initial image/dependency downloads require internet access.

## Frozen MVP baseline

- Single user on localhost, dashboard opens directly, no authentication, sessions, workspaces or tenant IDs. Publish only the web port on `127.0.0.1`; apply Host/Origin and content-type checks. This trust boundary assumes control of the local machine; shared or public deployment is outside the MVP.
- Next.js/React/TypeScript web UI and FastAPI backend, one worker, PostgreSQL with pgvector, and private local document/secrets volumes. No S3, MinIO, Redis, Celery, broker or separate vector service.
- Independent LLM and embedding settings, initially unconfigured. Local Ollama is optional; hosted inference requires explicit consent for each capability and may require external accounts, keys and payment. Persistent candidate data and vectors stay local; minimized text may leave the machine for configured hosted inference. No silent fallback or automatic model download.
- Manual vacancy criteria, PDF/DOCX uploads, reviewed profiles and evidence, attribute-level retrieval, deterministic evaluation, four experience scopes (general work, role-relevant, industry-specific and skill-specific), and manual shortlist/notes. Cosine similarity retrieves evidence; it is never a hiring score.
- Explicitly labelled synthetic demo and synthetic fixtures for tests, CI and benchmarks. Mock output must never silently score real uploaded CVs. No provider compatibility or quality results have been measured yet.

## Implementation guide

The local design specification at `docs/architecture/TalentVector_Design_Specification.md` is authoritative. Local architecture decisions record the inventory, dependencies, constraints, deferred scope and unresolved implementation choices. Local implementation plans define sequential tasks and acceptance gates: phases 0–7 are required; Phase 8 needs separate approval after the MVP. These files are not included in a clone.

Continue with the local Phase 1 plan, starting at T002. Reuse the supplied documentation; there are no existing runtime equivalents to migrate or duplicate. Pin and verify dependencies in Phase 1, add only implemented routes/handlers, generate contracts when APIs exist, and record actual checks and blockers in each local phase report. Keep `docs/` untracked. Runtime, security, platform and model-quality claims require implementation evidence in later phases.
