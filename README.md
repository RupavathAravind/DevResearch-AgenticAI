# DevResearch

An agentic software engineering assistant. Give it a GitHub repository and a task;
it finds the relevant code, researches the problem, plans, writes a patch and
tests, runs them in a Docker sandbox, retries on failure, reviews its own diff,
and opens a pull request **only after you approve it**.

## Workflow

```text
requirements → research → code retrieval → plan → baseline tests → code → write tests
                                                                    ↓
                  ┌──────────── failure analysis ← FAIL ── sandbox tests
                  ↓ (max 3 attempts)                                ↓ PASS
                 code                                            review ── REJECT → code
                                                                    ↓ APPROVE
                                                    human approval → commit, push, PR
```

## Understand a codebase

Besides fixing tasks, DevResearch answers questions about an indexed repository:

- **Ask** (retrieval-augmented generation): hybrid search picks code chunks, the model
  answers from them and cites files and lines. Citations that point to no supplied source
  are dropped, and an answer without a valid citation is marked as not confirmed. A cited
  answer can still be wrong, so check the lines.
- **Analyze**: a background task that asks five standard questions (or yours), combines
  the answers with codebase statistics and saves a report, downloadable as Markdown.
- **Codebase statistics**: files and lines by language and module, and the largest files,
  functions and classes. No model needed.

## Stack

Python 3.11+, FastAPI, LangGraph, PostgreSQL + pgvector, Tree-sitter,
sentence-transformers, Docker, GitHub REST API, and a dependency-free HTML
dashboard. Works with Anthropic or any OpenAI-compatible LLM API.

## Quick start

Requires Python 3.11+, Git and Docker.

```bash
cp .env.example .env            # add LLM_API_KEY (and GITHUB_TOKEN for PRs)
docker compose up -d
docker build -t devresearch-sandbox sandbox

cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-embeddings.txt            # or requirements.txt + EMBEDDING_PROVIDER=hash
alembic upgrade head
uvicorn app.main:app
```

Open <http://localhost:8000> for the dashboard, or `/docs` for the API.

### Command line (no database or server)

```bash
cd backend
python -m app.cli search --repo /path/to/repo "session timeout"
python -m app.cli stats --repo /path/to/repo
python -m app.cli ask --repo /path/to/repo "Where are sessions expired?"    # needs an LLM key
python -m app.cli analyze --repo /path/to/repo --output report.md          # needs an LLM key
python -m app.cli run --repo /path/to/repo --title "Fix the timeout" --output ../out
```

For `run`, the target must be a local git repository. The agent works on a copy and writes
`changes.diff` and `report.json` to the output folder.

## API

| Method and path | Purpose |
|---|---|
| `POST/GET /projects`, `GET /projects/{id}` | Projects |
| `POST/GET /projects/{id}/repository`, `POST .../clone` | Connect and clone |
| `POST /projects/{id}/repository/sync` | Pull the latest commits |
| `POST /projects/{id}/index`, `GET .../status` | Index in the background; only changed files are embedded |
| `POST /projects/{id}/search` | Hybrid code search |
| `POST /projects/{id}/ask` | Answer a question with file and line citations |
| `POST /projects/{id}/analyze`, `GET /projects/{id}/reports` | Start and list codebase reports |
| `GET /reports/{id}`, `GET /reports/{id}/markdown` | Read or download a report |
| `GET /projects/{id}/codebase-stats` | Size and structure of the indexed code |
| `POST/GET /tasks`, `GET /tasks/{id}` | Tasks (optionally from `issue_number`) |
| `POST /tasks/{id}/run` | Start a run |
| `GET /runs`, `GET /runs/{id}`, `GET /runs/{id}/events?after=` | Follow progress |
| `GET /runs/{id}/{research,plan,diff,tests,review,usage}` | Results |
| `POST /runs/{id}/approve`, `.../reject` | Human decision (approve opens the PR) |
| `GET /stats` | Run counts and success rate |
| `GET /analytics?days=&project_id=` | Success rate, attempts, duration, tokens, cost, failure types |
| `GET /analytics/runs.csv` | One row per run for further analysis |

## Scale

Indexing runs in the background, embeds in batches of 64 and skips unchanged
files. Search uses a pgvector HNSW index and a trigram index.

To measure it on your machine:

```bash
cd backend
python -m scripts.benchmark_scale --repo /path/to/a/large/repo
```

No measurements are published here yet.

## Testing

```bash
pip install -r backend/requirements-dev.txt
cd backend && pytest                 # unit and pipeline tests; no API key needed
TEST_DATABASE=1 pytest               # plus API tests against a disposable PostgreSQL
```

CI runs both, lints, builds the sandbox and validates the benchmark dataset.

## Limitations

- Test execution supports **Python** projects (pytest, or another command via
  `SANDBOX_TEST_COMMAND`). Other languages can be indexed and searched only.
- Projects that need services (databases, queues) cannot be tested, because the
  sandbox has no network.
- Files over 300 KB are not indexed. Indexing is one background thread, and
  every file is still read to detect changes.
- A single-user, local tool: one run at a time in a background thread, and a
  personal access token instead of GitHub OAuth.
- Agents are fixed pipeline steps; they do not choose their own tools.
- All affected and unaffected tests run each time (no test selection).
- No benchmark results are published yet. See [docs/evaluation.md](docs/evaluation.md).

## Future work

GitHub OAuth, a React frontend, a job queue, targeted test selection, more
languages, and a larger benchmark on real repositories.

## More

[Architecture](docs/architecture.md) · [Security](docs/security.md) · [Evaluation](docs/evaluation.md)
