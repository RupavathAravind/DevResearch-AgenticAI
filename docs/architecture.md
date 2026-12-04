# Architecture

| Folder (`backend/app`) | Responsibility |
|---|---|
| `api/`, `main.py` | HTTP routes, schemas, request protection |
| `models/`, `database.py` | SQLAlchemy models |
| `services/` | Inspection, parsing, chunking, ingestion, search, run lifecycle, analytics |
| `rag/` | Embedding providers, hybrid ranking and cited answers |
| `agents/` | State, prompts, output schemas, nodes, LangGraph wiring |
| `llm/` | LLM client, JSON validation, token and cost tracking |
| `tools/` | Guarded file access, git, GitHub, web research |
| `execution/` | Docker sandbox and test result parsing |

## Design choices

- **One graph with specialised nodes**, not independent chatting agents. Routing is
  a plain function (`agents/graph.py::next_step`) that LangGraph executes. Without
  LangGraph installed, an equivalent loop runs it.
- **The agent core has no web or database dependencies**, so the CLI, evaluation
  and API share it, and tests run it with a scripted model.
- **Patches are search/replace edits** that must match exactly once and apply all
  or nothing.
- **Hybrid retrieval**: `0.5 × semantic + 0.3 × keyword (BM25) + 0.2 × symbol/path`.
  Vector and keyword queries both nominate candidates.
- **Incremental ingestion**: each file is fingerprinted together with the chunker,
  parser and embedding model. Only changed files are re-embedded, in one
  transaction, so a failed run keeps the old index.
- **Search indexes**: HNSW (cosine) with iterative scans, because one index is
  shared by all repositories and results are filtered afterwards; a trigram index
  serves keyword candidates.
- **Run state** is stored as one JSON document per run, plus an event table for the
  timeline.
- Each run works in its own clone on branch `devresearch/task-<id>-run-<id>`.

## Run statuses

`queued → running → awaiting_approval → publishing → completed`, or `failed`
(tests never passed), `rejected_by_review`, `rejected` (by you), `error`.
