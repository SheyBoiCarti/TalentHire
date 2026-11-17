# TalentVector

TalentVector is a single-user, local-first recruitment assistant under development. Recruiters will approve vacancy requirements, review claims extracted from CVs and compare evidence-backed evaluations. AI extracts and retrieves evidence; deterministic rules calculate scores. Hiring decisions, shortlists and notes remain under recruiter control.

## Phase 1 foundation

The foundation includes a Next.js dashboard, same-origin streaming API proxy, FastAPI health endpoint, PostgreSQL/pgvector migrations and a worker heartbeat. Recruitment workflows and provider settings UI belong to later phases. Phase acceptance also requires a real synthetic LLM-and-embedding spike; mock tests do not satisfy that gate. See the local phase report for actual evidence and outstanding gates.

## Run locally

Install Docker Engine/Desktop with Docker Compose **2.24.4 or later** (the test override uses `!reset`). Initial image and dependency downloads need internet access.

```sh
docker compose up --build
```

Open **http://localhost:3000**. No TalentVector account, API key, model, GPU, paid service or `.env` edit is required. Both AI capabilities start unconfigured; startup makes no inference requests or model downloads. The dashboard shows API/database readiness and lets you retry a failed check.

Only the web port is published, on `127.0.0.1:3000`. The API, database and worker stay on the Compose network. Documents and secrets use private local volumes shared only by API and worker. This boundary assumes control of the local machine; public, LAN and tunnel deployments are outside the MVP.

```sh
docker compose ps
# Stop services while retaining data:
docker compose down
# Start again using the same volumes:
docker compose up -d --wait
```

`.env.example` lists optional local database/resource overrides. Keep real credentials and provider configurations out of Git. Normal startup does not need them.

## Checks

The tooling runs in the pinned application images, so host Python/Node are unnecessary for normal startup. Contract checking additionally uses host Python 3 and Make.

```sh
docker compose build
make test-unit
make test-integration
make test-e2e ARGS=tests/e2e/bootstrap.spec.ts
make lint
make contracts
make contracts-check
# Or run all gates:
make test
```

Integration tests create a random disposable database and never truncate the application database. Browser tests use the separate `talentvector-tests` Compose project, unpublished web port and independent volumes. Remove that disposable project explicitly after testing:

```sh
docker compose -p talentvector-tests -f compose.yaml -f compose.test.yaml --profile test down -v
```

Python/npm locks and immutable base-image digests are committed. The web production command uses a small Node ingress before Next's handler so forged forwarding headers can be rejected before Next adds its own headers. The API route streams multipart uploads and binary responses without buffering or re-encoding them. No upload feature is exposed until its owning phase implements it.

## Synthetic AI spike

After building the API image, run the explicitly labelled mock slice without a provider:

```sh
docker compose run --rm --no-deps \
  -v "$PWD/spikes:/workspace/spikes:ro" \
  api python /workspace/spikes/vertical_slice.py --mode mock
```

It validates source anchors, embeds validated synthetic claims, retrieves with cosine similarity and reports factual support separately from unresolved team attribution. The parser check is a suitability probe; application parser isolation belongs to a later phase. Mock output never verifies a real provider.

Real mode requires two operator-supplied JSON files and already available models. With local Python 3.12 and uv installed:

```sh
uv run --project apps/api python spikes/vertical_slice.py --mode real \
  --llm-config /absolute/path/llm.json \
  --embedding-config /absolute/path/embedding.json
```

Each file contains `provider`, `model`, optional `base_url`, `hosted`, `destination_consent`, optional expected `dimension`, optional `document_mode`/`query_mode`, and `adapter_revision` (`"1"`). For a hosted key, `key_env` names the environment variable to read; keep the key itself out of JSON. Hosted mode additionally requires **`--allow-hosted` and `destination_consent: true` independently in each hosted config**. Local Ollama uses `hosted: false`; its endpoint must be local. Container `localhost` refers to the container, so use explicit host-gateway networking when running local inference from Docker. No model IDs or credentials are inferred from the environment. Live-verified on 2026-11-17 with OpenRouter (`anthropic/claude-haiku-5.5`) and NVIDIA (`nvidia/nemotron-3.5-embed-8b`); see the local phase report for actual evidence.

## Architecture and scope

- Next.js/React/TypeScript, FastAPI/Pydantic, SQLAlchemy/Alembic and PostgreSQL/pgvector; one worker and private local volumes. No Redis, Celery, object store or separate vector service.
- Independent LLM and embedding ports. Hosted inference needs explicit consent for each capability/destination and may require external accounts, keys and payment. No silent fallback to another provider.
- Synthetic fixtures and explicitly labelled mock output only. Cosine similarity retrieves evidence; it is never a hiring score. No automatic hiring, rejection or shortlisting.
- No accounts, authentication, sessions, workspaces or tenant IDs.

The local authoritative specification is `docs/architecture/TalentVector_Design_Specification.md`. Plans, architecture decisions and phase reports under `docs/` intentionally remain untracked and are absent from a clone. Phases 0–7 are required; Phase 8 needs separate approval. Runtime claims require actual implementation and test evidence; no production-readiness or model-quality claim is made.
