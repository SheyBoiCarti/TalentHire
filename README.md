# TalentHire

TalentHire is a local-first recruiting workspace for reviewing CVs against a job's hiring criteria. Set the criteria and their weights, upload CVs, and inspect each applicant's score alongside the passages that support it. You decide who to shortlist and can record why.

Built with Next.js, TypeScript, FastAPI, and PostgreSQL with pgvector. Docker Compose runs the UI, API, database, and background worker on your machine.

[Try the demo](#try-the-demo) · [See the workflow](#recruiting-workflow) · [Set hiring criteria](#set-hiring-criteria) · [Explore the architecture](ARCHITECTURE.md) · [Run the checks](#development)

![TalentHire match review showing criterion scores beside the original CV with a cited passage highlighted](docs/screenshots/match-evidence.png)

## Try the demo

From the repository root, with Docker and Docker Compose 2.24.4 or newer:

```sh
APP_DEMO_MODE=synthetic docker compose -p talenthire-demo up --build -d --wait
```

Open [localhost:3000](http://localhost:3000). The first build downloads images and dependencies. The demo uses bundled synthetic CVs and built-in Mock providers, so it needs no account, API key, or model download. If another workspace is using port 3000, stop its web service first. The `talenthire-demo` project keeps its own database and files.

1. On the dashboard, select **Open Software Engineer demo**.
2. Open **Criteria** and select **Use these criteria** to activate the draft.
3. On **Applicants**, select **Upload CVs**, expand **Synthetic demo CVs**, and download the three PDFs. Select those files and submit the upload.
4. When the scores appear, select **Review** on Mira Chen's row and click a citation to jump to the matching passage. Select two or three applicants and choose **Compare** to see how they scored on each criterion.

The [synthetic CVs](apps/api/tests/fixtures/demo_manifest.json) follow the same upload, parsing, ranking, and review flow. Mira scores 100 because her CV describes her own work on all three criteria. Noah and Elena both score 70 for different reasons. Noah lists automated testing without a work example. Elena describes API work at the team level without identifying her own contribution.

Stop the demo with `docker compose -p talenthire-demo down`. Restarting the same project preserves its data.

## Recruiting workflow

1. **Set up a role.** Create a vacancy and write its description. Draft criteria yourself or ask a configured language model to suggest them. Edit the draft, assign weights totaling 100 points, and activate it.
2. **Build the applicant pool.** Add applicants manually or upload text-based PDF and DOCX files. With a language model configured, the worker extracts CV information and ranks applicants as readable CVs finish processing. Upload receipts show files that need attention.
3. **Review the evidence.** The top matches view shows the first 20 results. **View all applicants** opens the searchable pool. **Review** shows points, reasoning, and CV citations for each criterion. PDF citations jump to the source page. DOCX evidence is shown as source text.
4. **Make a decision.** Compare up to three applicants, record notes, and change shortlist status. These decisions are saved with the application and survive score refreshes.

### Ranked applicants

![TalentHire Applicants tab showing three synthetic applicants ranked for the Software Engineer vacancy](docs/screenshots/applicants.png)

### Applicant comparison

![Three synthetic applicants compared side by side by score and criterion](docs/screenshots/comparison.png)

More views · [Dashboard](docs/screenshots/dashboard.png) · [Mobile match review](docs/screenshots/mobile-match.png)

## Set hiring criteria

Each criterion asks one question about a candidate's CV. Choose the strategy that matches the evidence you need for a named skill, a requirement, or time spent in relevant work.

1. Open a vacancy and go to **Criteria**. Select **Add a criterion** or edit an existing row. With a language model configured, **Suggest criteria** can draft options from the job description. Review them and use **Add selected** to bring the ones you want into the draft.
2. Name the criterion, select a strategy, fill its fields, and choose a priority and weight. **Required** and **Preferred** criteria need positive whole-number weights that add up to **100** across the draft. **Optional** criteria carry zero weight.
3. Select **Done** to return to the draft. **Save criteria draft** keeps the draft for later and leaves the current scoring criteria active. **Use these criteria** activates a new version and starts ranking against it. [See the draft and active criteria side by side](docs/screenshots/criteria.png)

![The in-app Strategy guide explaining Skill check, AI requirement check, and Work experience duration](docs/screenshots/criteria-strategy-guide.png)

### Choose an evaluation strategy

| Strategy | What to enter | How it evaluates the CV |
| --- | --- | --- |
| **Skill check** | A named skill such as **Python**. Add **Go** on its own line under **Alternative skills** if either language is acceptable. [See the skill editor](docs/screenshots/criteria-skill-check.png) | Uses deterministic keyword and alias matching against CV evidence. A skill listed on the CV can satisfy the check. The primary skill and its alternatives share one weight, and the strongest supported match counts once. |
| **AI requirement check** | Write the evidence you want to find, such as **Built and maintained production REST APIs**, and select a requirement type. [See the requirement editor](docs/screenshots/criteria-ai-requirement.png) | An embedding model finds relevant passages, including passages that use different wording. A language model judges what those passages demonstrate, and the scorer checks the citation against the original CV. A related passage can appear for review without earning points. |
| **Work experience duration** | Set a minimum in whole months, such as **24**. Optionally enter a scope such as **Backend software engineering** and select accepted work types such as **Full-time** and **Contract**. [See the duration editor](docs/screenshots/criteria-experience-duration.png) | Counts distinct, CV-supported calendar months. For example, January–December 2022 and July 2022–June 2023 total **18 months**. A language model checks role relevance when you enter a scope. An empty scope counts all dated employment, subject to any work-type filter. |

For **AI requirement check**, the requirement type determines what qualifies:

- **Work & skill usage** looks for a concrete action the candidate personally performed, such as maintaining production API endpoints. A tools list or a team achievement with no individual contribution is related evidence.
- **Degree or certification** looks for a completed credential or an equivalent, such as a bachelor's degree in computer science or a related field.
- **General or domain background** looks for direct evidence of a requirement such as experience in regulated healthcare environments.

CV uploads need a language model for structured extraction. The **AI requirement check** also needs an embedding model for passage retrieval. The built-in synthetic demo configures both capabilities.

### Read the score

A criterion's weight is its maximum contribution to the match score. Full support earns the full weight. Partial support earns half, such as when clear employment dates establish some experience below the minimum. Contradicted, missing, unresolved, or conflicting evidence earns no points, and the breakdown shows the reason. An applicant with no assessed criteria has no numeric score. Any **Required** criterion without full support appears as a required gap, and the applicant can still appear in the ranking.

For example, consider **40 points** for Python or Go, **35** for personally delivering production APIs, and **25** for 24 months of backend experience. An applicant who satisfies the first two criteria and demonstrates 18 months earns **87.5 / 100** (40 + 35 + 12.5). Open **Review** to see how each criterion was assessed and inspect its citations.

## How it works

The browser calls a same-origin Next.js proxy, which forwards API requests to FastAPI on the Compose network. FastAPI stores recruiting records and queues background work in PostgreSQL. The Python worker parses documents, checks extracted claims against source text, and produces versioned ranking results. API and worker share a private volume for original CVs. The browser reads results through the API as processing advances.

See the [architecture guide](ARCHITECTURE.md) for the service and upload diagrams, data model, ranking lifecycle, and code entry points.

## Run a regular workspace

Stop the demo's web service or bring the demo down to free port 3000, then run:

```sh
docker compose up --build -d --wait
docker compose ps
```

Open [localhost:3000](http://localhost:3000). Vacancies, manually added applicants, notes, and shortlists work without AI. In **AI settings**, configure a language model for CV extraction and criteria suggestions. Add an embedding model if you use **AI requirement check** criteria. Ollama can run models locally. Hosted providers require consent for the specific destination and can receive CV text or criteria relevant to the task.

The default stack is a single-user workspace with a loopback-only browser port and no sign-in. Keep it on your machine. See [local operations](OPERATIONS.md) for provider options, data storage, backup, and restore.

## Development

The [GitHub Actions workflow](.github/workflows/ci.yml) runs unit and integration tests, browser tests, lint, type checks, dependency audits, and OpenAPI contract checks. The [generated API contract](packages/api-types/openapi.json) describes the HTTP interface used by the web app.

```sh
docker compose build api web
make test-unit
make test-integration
make lint
make contracts-check
make test-e2e
```

Browser tests use the separate `talentvector-tests` Compose project and synthetic providers. See [local operations](OPERATIONS.md#development-checks) for host-side requirements and test cleanup.
