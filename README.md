# TalentVector

TalentVector is a single-user, local-first recruitment workspace. It combines structured manual recruitment workflows with optional, privacy-respecting AI capabilities.

TalentVector evaluates the vacancy’s weighted criteria against candidate CVs and ranks the full applicant pool. Skill checks use keywords and aliases. AI requirement checks cite verbatim CV evidence. Experience duration uses source-grounded employment dates and counts overlapping months once. Recruiters set the criteria, review the evidence, and make the shortlist decisions.

---

## Quick Start

### Prerequisites
- **Docker Engine** (24.0+ recommended)
- **Docker Compose >= 2.24.4** (Compose >= 2.24.4 is required for isolated test profile configuration)
- Internet connection during the initial build to download base images and dependencies (subsequent runs operate completely offline).

### 1. Launch the Stack
```sh
docker compose up --build -d
```
Open **[http://localhost:3000](http://localhost:3000)** in your browser.

No account creation, sign-in, API keys, `.env` file, GPU, or third-party service subscriptions are required to start or use the application.

### 2. Verify Stack Status
```sh
docker compose ps
```
All four services (`db`, `api`, `worker`, `web`) will report `healthy`.

### 3. Stop or Restart
```sh
# Stop containers while preserving all data volumes
docker compose down

# Resume with existing data
docker compose up -d --wait
```

---

## Localhost Security & Architecture

TalentVector is engineered from the ground up for strict local privacy:

```
+-----------------------------------------------------------------------+
| Linux Host Machine                                                    |
|                                                                       |
|   Browser (Recruiter)                                                 |
|     │                                                                 |
|     ▼                                                                 |
|   127.0.0.1:3000 (Loopback only)                                      |
|     │                                                                 |
|  ┌──┴──────────────────────────────────────────────────────────────┐  |
|  │ web (Next.js 15 SSR & Ingress Reverse Proxy)                    │  |
|  └──┬──────────────────────────────────────────────────────────────┘  |
|     │ Internal Docker Network (talenthire_default)                    |
|     ├──► api:8000 (FastAPI Backend, no published ports)               |
|     │     ├── Private Volume: /data/documents                         |
|     │     └── Private Volume: /data/secrets                           |
|     ├──► worker (Python Background Processor, no published ports)     |
|     │     ├── Private Volume: /data/documents                         |
|     │     └── Private Volume: /data/secrets                           |
|     └──► db:5432 (PostgreSQL 17 + pgvector, no published ports)       |
|           └── Private Volume: database                                |
+-----------------------------------------------------------------------+
```

- **Loopback Ingress:** Only the `web` container publishes a port, bound strictly to `127.0.0.1:3000:3000`. The service is unreachable from external networks, LAN, or remote interfaces.
- **Backend Isolation:** `api`, `worker`, and `db` expose zero published host ports. They communicate exclusively through the internal Docker bridge network.
- **Private Volume Compartmentalization:**
  - `documents` (`/data/documents`): Raw uploaded CV files and extracted text. Mounted exclusively into `api` and `worker`. Never mounted into `web`.
  - `secrets` (`/data/secrets`): Local encryption keys for optional provider credentials. Mounted exclusively into `api` and `worker`. Never mounted into `web`.
  - `database`: PostgreSQL 17 data with vector index storage.
- **Single-User Trust Model:** TalentVector runs as a personal local workspace. There are no user accounts, passwords, sessions, or multi-tenant boundaries.
- **Host & Origin Validation:** The web ingress verifies the `Host` and `Origin` headers against allowed loopback values (`localhost:3000`, `127.0.0.1:3000`), rejecting hostile DNS-rebinding or cross-site requests with HTTP 403. Spoofed forwarding headers (`Forwarded`, `X-Forwarded-*`, `X-Tv-*`) are strictly rejected.

---

## Pure Manual Recruiting (Zero AI Required)

TalentVector is completely functional without configuring any AI models or API keys:
1. **Create Vacancies:** Open **Vacancies** and define a new role with description.
2. **Define Criteria:** Add structured skills, experience duration, and minimum qualifications.
3. **Activate criteria:** Assign weights totaling 100 points and select **Use these criteria**.
4. **Attach Candidates:** Add candidates manually to the vacancy.
5. **Review & Shortlist:** Review candidate details, record recruiter notes, and update candidate stages manually.

All manual data persists in the local database and survives container restarts.

---

## Optional AI Provider Configuration

AI capabilities are independent and optional:
- **Language Model (LLM):** Suggests criteria from job descriptions and extracts structured claims from uploaded CVs.
- **Embedding Model:** Supports semantic retrieval for legacy evaluations. Automatic CV ranking uses the grounded claims from the language model.

Open a vacancy on **Applicants** to upload PDFs or DOCX files. The worker evaluates each readable CV when criteria are active. Review the top 20 through **View match**, or search the full pool with **View all applicants**. A match includes the original PDF, criterion points, and cited evidence. DOCX files include a source text view and a download link. The **Shortlist** tab retains recruiter notes and decisions as scores refresh.

### Supported Providers
1. **Ollama (Local / Self-Hosted):**
   - Connects to an Ollama instance running on the host machine.
   - Endpoint: `http://host.docker.internal:11434`
   - Docker Compose pre-configures `extra_hosts: ["host.docker.internal:host-gateway"]` on Linux for both `api` and `worker`.
   - Set `Hosted: false`. No API keys or remote data transfer.
2. **OpenAI / Anthropic (Hosted Cloud):**
   - Enter your provider API key in **AI Settings** (`/settings`).
   - Keys are stored encrypted in the local `/data/secrets` volume and are never returned in API responses or logs.
   - **Explicit Consent Requirement:** Hosted providers require explicit opt-in confirmation (`Hosted: true` and destination agreement) before any candidate text or criteria data is transmitted.
   - **No Silent Downloads:** TalentVector never downloads models automatically or incurs unexpected bandwidth/costs.

### Match Work Described in Different Words

Choose **AI requirement check**, select **Work & skill usage**, and describe the work you want to see. For example, **Built or maintained backend APIs**. The embedding model finds related passages in each CV, and the language model assesses what the quoted passage shows the candidate did. Implementing Express routes can count as API work. A framework list is a lead for review. Open **View match** to see the result and the original quote.

This strategy uses both configured AI providers. Use **Skill presence** or **Skill in context** for named technologies such as React or Angular.

### Synthetic Demo Mode

Start a separate synthetic workspace. If your regular workspace already uses port 3000, stop its web service first.

```sh
APP_DEMO_MODE=synthetic docker compose -p talentvector-demo up --build -d --wait
```

1. Open [the local dashboard](http://localhost:3000) and select **Open Software Engineer demo**. This creates the sample vacancy with a criteria draft and configures Mock for any unconfigured AI capability.
2. Read the job description on **Overview**. On **Criteria**, select **Use these criteria** to activate the draft requirements for Python backend development, automated testing, and REST API development.
3. On **Applicants**, download the three **Synthetic demo CVs** and select them under **Upload CVs**. The ranking updates as each CV is processed.
4. Open **View match** to inspect the points and CV passages. Mira Chen provides individual evidence for all three requirements. Noah Patel lists automated testing without a work example. Elena Ruiz describes a team API project without specifying her contribution. Select two applicants to compare their results.

The demo runs locally with `mock / synthetic-v1` for extraction and embeddings. It requires no hosted provider, API key, or model download. The bundled vacancy, criteria, and PDF files are in the [demo fixtures](apps/api/tests/fixtures/demo_manifest.json).

---

## Data Management & Recovery

### Data Locations
| Data Category | Container Path | Docker Named Volume | Description |
| --- | --- | --- | --- |
| **Relational Data** | `/var/lib/postgresql/data` | `database` | PostgreSQL 17 relational tables and pgvector embeddings |
| **Documents** | `/data/documents` | `documents` | Original CV uploads, temporary staging, and extracted text |
| **Secrets** | `/data/secrets` | `secrets` | Local encryption key files for stored provider credentials |

### Tombstone Deletion
Deleting a candidate or vacancy sets an immediate database tombstone, preventing any further retrieval or evaluation. The background worker asynchronously executes a cleanup job to securely shred the corresponding files from `/data/documents`.

### Backup CLI
The backup CLI acquires a maintenance lock, dumps the PostgreSQL database, and packages `/data/documents` into an integrity-verified archive:

```sh
# Run backup to a host directory (e.g., ./backups)
docker compose run --rm -v "$(pwd)/backups:/backups" api \
  python -m app.cli.backup --destination /backups/backup_$(date +%Y%m%d_%H%M%S)
```
The backup creates:
- `database.dump`: Custom-format PostgreSQL dump.
- `documents.tar`: Tar archive of documents.
- `manifest.json`: Metadata containing timestamps, versions, and SHA-256 digests.

> [!IMPORTANT]
> **Plaintext Keys Excluded:** For security, local encryption keys in `/data/secrets` are strictly excluded from backups. Retain your external provider API keys securely in your password manager.

### Restore CLI
Stop the writers before restoring. Choose a database name that does not exist and an empty directory that the Compose API user (UID 10001) can write to.

```sh
docker compose stop api worker web
docker compose run --rm -v "$(pwd)/backups:/backups:ro" \
  -v "$(pwd)/restored-docs:/restored-docs" api \
  python -m app.cli.restore \
    --source /backups/manual-backup-1 \
    --target-db talentvector_restored \
    --target-documents /restored-docs
```

The CLI verifies the backup digests, database ownership relationships, and each restored document's size and digest. If restoration fails after creating the target database, it retains that database for inspection. Use a fresh target for another attempt.

### Destructive Reset
To completely wipe all data and return to an empty, unconfigured installation:
```sh
# WARNING: Permanently deletes all database records, documents, and secrets
docker compose down -v
```

---

## Platform Support & Measured Metrics

### Tested Platforms
| Platform | OS / Kernel | Docker Engine | Docker Compose | Verification Status |
| --- | --- | --- | --- | --- |
| **Ubuntu Linux 24.04 LTS** | Kernel 7.0.0-aws (x86_64) | 29.1.3 | 2.40.3 | **Verified** (Full unit, integration, and Playwright E2E suites passing) |
| **Ubuntu Linux 22.04 LTS** | Kernel 5.15 / 6.5 (x86_64) | 24.0+ | >= 2.24.4 | **Compatible** |
| **macOS (Apple Silicon / Intel)** | Darwin / macOS 14+ | Docker Desktop | >= 2.24.4 | *Unverified without real test run* |
| **Windows 11 / 10** | WSL2 (Ubuntu) | Docker Desktop | >= 2.24.4 | *Unverified without real test run* |

### Measured Resource Consumption (Idle Stack)
Measured on Ubuntu 24.04 LTS with all four containers healthy:

| Service | Memory Usage / Limit | CPU Usage | Storage Footprint | Healthcheck Interval |
| --- | --- | --- | --- | --- |
| **`web`** | ~88 MiB / 768 MiB (11.5%) | ~0.05% | ~1.39 GB image | 5s |
| **`api`** | ~83 MiB / 512 MiB (16.2%) | ~0.17% | ~1.26 GB image | 5s |
| **`worker`** | ~70 MiB / 512 MiB (13.7%) | ~0.18% | ~1.18 GB image | 20s |
| **`db`** | ~44–73 MiB / 512 MiB (14.3%) | ~4.2% | ~653 MB image | 5s |
| **Total Stack** | **~285–314 MiB** (Capped at 2.25 GiB) | **< 5% CPU** | **~4.5 GB total** | — |

- **Startup Latency:** ~12–15 seconds from `docker compose up -d --wait` to all four services healthy.
- **Heartbeat Frequency:** Background worker updates `worker_heartbeat` singleton timestamp every 20 seconds.

### Recruiter Ranking Scale

In one Docker Compose run, uploading, parsing, and ranking 1,000 synthetic PDFs took **24 minutes and 49 seconds** with a single worker limited to one CPU and 512 MiB. All 1,000 CVs were ranked without profile approvals or fact confirmations. All 20 first-page matches came from the final upload batch. Repeat the measurement with `make test-ranking-scale`.

### Live-Tested Provider Verification Matrix
| Capability | Provider | Model | Dimensions | Verification Date | Mode |
| --- | --- | --- | --- | --- | --- |
| **LLM** | OpenRouter | `anthropic/claude-haiku-5.5` | — | 2026-11-17 | Live API |
| **Embedding** | NVIDIA NIM | `nvidia/nemotron-3.5-embed-8b` | 4096 | 2026-11-17 | Live API |
| **LLM** | Ollama | `llama3.2:latest` | — | Operator-Configured | Local (`host.docker.internal`) |
| **Embedding** | Ollama | `nomic-embed-text:latest` | 768 | Operator-Configured | Local (`host.docker.internal`) |
| **Synthetic** | Mock | `synthetic-v1` | 384 | Automated CI | Local mock |

*OpenAI and Anthropic direct adapters are verified via strict contract schemas and mock test suites; live invocation requires operator API credentials.*

---

## Development & Test Suite

TalentVector includes comprehensive quality gates that run inside isolated Docker containers:

```sh
# 1. Unit tests (FastAPI backend + Vitest frontend)
make test-unit

# 2. Integration tests (PostgreSQL + pgvector, excluded host tests)
make test-integration

# Measure upload, extraction, and ranking time for 1,000 synthetic CVs
make test-ranking-scale

# 3. Host release boundary test (verifies compose published ports and volume isolation)
uv run --project apps/api pytest apps/api/tests/integration/test_release_boundary.py

# 4. Playwright E2E browser tests (runs in disposable talentvector-tests project)
make test-e2e

# 5. Linting and type checking (Ruff, Mypy strict, ESLint, TypeScript)
make lint

# 6. OpenAPI contract drift check
make contracts-check

# 7. Run entire suite
make test
```

Tear down disposable test volumes after running E2E suites:
```sh
docker compose -p talentvector-tests -f compose.yaml -f compose.test.yaml --profile test down -v --remove-orphans
```
