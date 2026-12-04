# Evaluation

A task is **solved** only when hidden tests, which the agent never sees, pass in the
sandbox. The agent's own tests are removed before judging.

```bash
docker build -t devresearch-sandbox sandbox
python -m evaluation.runner --validate                            # no LLM needed
python -m evaluation.runner --modes baseline rag planning full    # uses your API key
```

| Mode | Retrieval | Planning | Research, tests, review, retry |
|---|---|---|---|
| `baseline` | no (files in listing order) | no | no |
| `rag` | yes | no | no |
| `planning` | yes | yes | no |
| `full` | yes | yes | yes |

Reports (JSON and a markdown table) are written to `evaluation/reports/`.

## The sample dataset

Three small tasks that check the harness works. The repository is tiny, so every
file fits in the prompt and it **cannot** show a benefit from retrieval. For
meaningful comparisons, add 10 or more tasks on a larger project.

## Adding a task

1. Put the project in `datasets/<name>/repo/` (it needs a `tests/` folder).
2. Describe each task in `datasets/<name>/tasks.json`.
3. Add `hidden/<id>.py`, a test that fails before the fix.
4. Add `solutions/<id>.json`, a list of `[path, search, replace]` edits.
5. Run `python -m evaluation.runner --dataset evaluation/datasets/<name> --validate`.
