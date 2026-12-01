# TalentHire architecture

[Back to the README](README.md)

## Runtime

```mermaid
flowchart LR
    Recruiter["Recruiter browser"]
    Provider["Optional AI provider"]
    subgraph Local["Docker Compose on the recruiter's machine"]
        Web["Next.js web and same-origin API proxy"]
        API["FastAPI API"]
        Worker["Python worker"]
        DB[("PostgreSQL 17 + pgvector")]
        CV[("Documents volume")]
        Keys[("Secrets volume")]
        Web --> API
        API --> DB
        Worker --> DB
        API --> CV
        Worker --> CV
        API --> Keys
        Worker --> Keys
    end
    Recruiter -->|"127.0.0.1:3000"| Web
    API -.->|"Settings probes"| Provider
    Worker -.->|"Extraction and evidence jobs"| Provider
```

| Component | Responsibility |
| --- | --- |
| [Web](apps/web/src/app) | Dashboard, vacancies, criteria, applicant review, and settings. The [ingress](apps/web/server.mjs) validates the request host and origin. The [API proxy](apps/web/src/lib/proxy.ts) streams uploads and document responses between browser and API. |
| [API](apps/api/app/routers.py) | Validates and persists recruiting changes, serves applicant and match views, handles uploads, and queues background work. Alembic applies [schema migrations](apps/api/migrations/versions) at startup. |
| [Worker](apps/api/app/workers/main.py) | Processes leased PostgreSQL jobs for extraction, AI evidence, criteria suggestions, indexing, and cleanup. It also checks for ranking work. The [queue](apps/api/app/jobs/queue.py) uses row locks, lease expiry, and idempotency keys to coordinate ownership and retries. |
| [Storage](compose.yaml) | PostgreSQL holds application state, CV source blocks, ranking results, and vectors. Separate volumes hold original documents and provider secrets. The API and worker mount both volumes. |

Docker Compose publishes only the web service on loopback. The browser uses that single entry point for UI and API requests. The stack assumes one trusted local user and has no authentication or tenant isolation.

The database doubles as the job queue. The API can save an accepted upload and enqueue extraction in the same transaction, and the worker can retry a job after its lease expires. This keeps local setup to four services and lets the browser remain responsive while CVs are processed.

## From CV upload to shortlist

```mermaid
sequenceDiagram
    actor R as Recruiter
    participant W as Next.js
    participant A as FastAPI
    participant D as PostgreSQL
    participant J as Worker
    R->>W: Activate criteria and upload CVs
    W->>A: Forward requests
    A->>D: Save criteria, upload receipts and extraction jobs
    A-->>R: Return receipts via the web proxy
    J->>D: Lease extraction jobs
    Note over J: Parse CV, extract claims and validate source citations
    J->>D: Save CV source blocks and profile
    Note over J: Gather optional AI evidence and compute weighted scores
    J->>D: Save ranking results under the active criteria version
    R->>W: Open match or compare applicants
    W->>A: Read ranking and evidence
    A->>D: Read published scores and source references
    A-->>R: Show points, evidence and original CV via the web proxy
    R->>A: Record note or shortlist decision via the web proxy
    A->>D: Save application review action
```

1. **Criteria.** A vacancy owns a draft and an active criteria version. Edits can accumulate in a draft before they affect rankings. Activation validates the typed criteria and their weights and selects the version for scoring. Job descriptions can also produce AI suggestions for recruiter review. [Criteria schema](apps/api/app/modules/vacancies/criteria.py) · [Vacancy service](apps/api/app/modules/vacancies/service.py)
2. **Intake.** A vacancy upload creates per-file receipts and queues extraction for accepted files. The API stores originals in the documents volume. The worker extracts text in a bounded subprocess and sends source blocks to the configured language model for structured extraction. The extraction code checks cited offsets and quotes against the parsed source. [Upload service](apps/api/app/modules/documents/upload.py) · [Extraction handler](apps/api/app/jobs/handlers/documents.py) · [Claim validation](apps/api/app/modules/documents/extraction.py)
3. **Evidence and scoring.** Skill checks match named technologies and aliases. AI requirement checks retrieve relevant passages and assess work, credentials, or other requirements using the configured models. The scorer validates their citations against the CV. Experience criteria calculate a union of grounded employment months and can use AI to assess whether roles fit a free-text scope. A weighted aggregation computes the demonstrated match, and unmet mandatory criteria appear as gaps. [Ranking scorer](apps/api/app/modules/evaluation/ranking_scoring.py) · [AI evidence](apps/api/app/modules/evaluation/work_evidence.py) · [Duration rules](apps/api/app/modules/evaluation/duration.py)
4. **Publication.** Ranking runs bind results to a criteria version and a scoring configuration. Results reference the applicant and the CV profile version used. The initial run can show matches as they arrive. When a new criteria version is active, the last published run stays visible until the replacement is ready. The API sorts scored applicants across the vacancy and returns the requested page. [Ranking lifecycle](apps/api/app/modules/evaluation/ranking.py) · [Ranking models](apps/api/app/modules/evaluation/ranking_models.py)
5. **Review.** The match view resolves citations into PDF page locations or DOCX source text. Notes, decisions, and shortlist history belong to the application, which connects a candidate to a vacancy. A candidate may have applications for multiple vacancies. Application review state persists through new ranking runs. [Evidence viewer](apps/web/src/components/original-cv.tsx) · [Application review](apps/api/app/modules/applications/review.py)

## Code map

| Path | What to look for |
| --- | --- |
| [apps/web/src](apps/web/src) | Next.js routes, React Query data fetching, applicant comparison, and the original CV viewer |
| [apps/api/app/modules](apps/api/app/modules) | Vacancy criteria, application review, candidates and profile versions, documents, ranking and evaluation, retrieval, and provider settings |
| [apps/api/app/jobs](apps/api/app/jobs) | Job lifecycles and the handlers for extraction, AI evidence, suggestions, indexing, and deletion |
| [apps/api/app/integrations/ai](apps/api/app/integrations/ai) | Separate language-model and embedding interfaces, transport, and deterministic demo providers |
| [packages/api-types](packages/api-types) | Generated OpenAPI schema and TypeScript types shared with the web client |
| [benchmarks](benchmarks) | Synthetic datasets and tools for measuring evaluation and retrieval behavior |

The recruiter UI uses automatic CV ranking. The API also retains an explicit evaluation workflow over approved and, where needed, indexed candidate profiles. Both live in the evaluation module. [Automatic ranking](apps/api/app/modules/evaluation/ranking.py) · [Explicit evaluation](apps/api/app/modules/evaluation/service.py)
