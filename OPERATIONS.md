# Local operations

[Back to the README](README.md)

## AI providers

Open **AI settings** to configure each capability independently. A language model extracts CV facts and drafts criteria. An embedding model enables passage retrieval for AI requirement checks. Scoped experience checks use the language model to assess role relevance.

| Capability | Supported adapters |
| --- | --- |
| Language model | Anthropic, Gemini, Ollama, OpenAI, OpenRouter, custom endpoint, Mock |
| Embeddings | Gemini, NVIDIA, Ollama, OpenAI, custom endpoint, Mock |

- **Ollama.** Run it on a Docker-reachable host endpoint, such as `http://host.docker.internal:11434`, and select a model you have already installed. Leave **Hosted** off.
- **Hosted providers.** Enter the model and key, then explicitly consent to sending requests to the configured destination. Requests can contain job descriptions, criteria, or CV text depending on the operation. Changing the destination requires new consent.
- **Mock.** The bundled synthetic demo configures its own deterministic language-model and embedding providers.

The [provider factory](apps/api/app/integrations/ai/factory.py) lists the available adapters. The [settings schema](apps/api/app/modules/settings/schemas.py) defines how destination consent is recorded.

## Storage and backup

| Compose volume | Container path | Contents |
| --- | --- | --- |
| `database` | `/var/lib/postgresql/data` | Recruiting records, extracted CV text, provider configuration metadata, job history, and pgvector data |
| `documents` | `/data/documents` | Uploaded CVs and working files |
| `secrets` | `/data/secrets` | Locally encrypted provider credentials and key material |

`docker compose down` preserves these volumes. `docker compose down -v` permanently removes the project's volumes and data. For demo operations, pass `-p talenthire-demo` to target the demo project.

### Back up a workspace

Leave `db` running and stop `web`, `api`, and `worker` so the backup can acquire its maintenance lock. Create a host backup directory writable by the API container user (UID 10001 in the supplied image).

```sh
docker compose stop web api worker
docker compose run --rm --no-deps -v "$(pwd)/backups:/backups" api \
  python -m app.cli.backup --destination /backups/manual-backup-1
docker compose up -d --wait
```

The backup includes a PostgreSQL dump, document archive, and a manifest with checksums. Store it privately because it can contain CVs and recruiting records. Provider secrets are outside the archive. Keep a separate copy of provider credentials if you plan to use them after a restore.

### Restore to a fresh target

Keep `db` running and stop `web`, `api`, and `worker`. Use a database name that does not exist and an empty host directory writable by UID 10001.

```sh
docker compose stop web api worker
docker compose run --rm --no-deps \
  -v "$(pwd)/backups:/backups:ro" \
  -v "$(pwd)/restored-docs:/restored-docs" api \
  python -m app.cli.restore \
    --source /backups/manual-backup-1 \
    --target-db talenthire_restored \
    --target-documents /restored-docs
```

The [restore CLI](apps/api/app/cli/restore.py) checks the manifest, verifies document integrity, and clears stored credential references. The command creates a separate database and document directory. To use the restored data, configure the API and worker to use both restored targets and re-enter provider keys.

## Development checks

The `docs/` directory is reserved for PNG screenshots directly under `docs/screenshots/`. GitHub Actions checks every commit that touches `docs/`. To enable the staged-file check before committing in a fresh clone, run `git config core.hooksPath .githooks` on a machine with Python 3.

- `make test-unit` runs Python and web unit tests in the API and web images.
- `make test-integration` runs API tests against PostgreSQL with pgvector.
- `make test-host` checks the Compose port and volume boundaries. It needs `uv` available on the host.
- `make test-e2e` builds an isolated Compose stack and runs Playwright with synthetic providers.
- `make lint` runs Ruff, mypy, the Python import boundary check, ESLint, and TypeScript.
- `make contracts-check` checks the generated OpenAPI and TypeScript contracts. It needs Python 3 and Docker Compose on the host.
- `make test-ranking-scale` runs the 1,000-CV synthetic workload.

Run `make test` for the standard suite. To remove the disposable browser-test stack and its volumes:

```sh
docker compose -p talentvector-tests -f compose.yaml -f compose.test.yaml \
  --profile test down -v --remove-orphans
```
