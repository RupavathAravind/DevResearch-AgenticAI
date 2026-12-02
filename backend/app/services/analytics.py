"""Aggregates over finished agent runs. Pure functions, no database."""

import csv
import io
import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from statistics import mean

IN_PROGRESS = {"queued", "running"}
SUCCESSFUL = {"awaiting_approval", "publishing", "completed", "rejected"}


@dataclass
class RunRecord:
    run_id: int
    project_id: int
    status: str
    started_at: datetime
    duration_seconds: float | None
    attempts: int
    input_tokens: int
    output_tokens: int
    estimated_cost: float | None
    failure_category: str | None
    tests_passed: bool


def to_record(
    run_id: int,
    project_id: int,
    status: str,
    started_at: datetime,
    completed_at: datetime | None,
    attempts: int,
    result: dict | None,
) -> RunRecord:
    result = result or {}
    usage = result.get("usage") or {}
    tests = result.get("test_results") or []
    last = tests[-1] if tests else {}
    category = None

    if status == "error":
        category = "AGENT_ERROR"
    elif status == "rejected_by_review":
        category = "REVIEW_REJECTED"
    elif status == "failed":
        category = last.get("category") or "NO_CHANGES"

    duration = (
        round((completed_at - started_at).total_seconds(), 1) if completed_at else None
    )
    return RunRecord(
        run_id,
        project_id,
        status,
        started_at,
        duration,
        attempts or 0,
        usage.get("input_tokens", 0),
        usage.get("output_tokens", 0),
        usage.get("estimated_cost"),
        category,
        bool(last.get("passed")),
    )


def _percentile(values: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile."""

    if not values:
        return None

    ordered = sorted(values)
    return ordered[max(math.ceil(fraction * len(ordered)) - 1, 0)]


def _summary(records: list[RunRecord]) -> dict:
    finished = [r for r in records if r.status not in IN_PROGRESS]
    # A human rejecting a passing patch is not an agent failure to produce one.
    successful = [r for r in finished if r.status in SUCCESSFUL]
    durations = [r.duration_seconds for r in finished if r.duration_seconds is not None]
    costs = [r.estimated_cost for r in finished if r.estimated_cost is not None]
    attempted = [r.attempts for r in finished if r.attempts]

    return {
        "runs": len(records),
        "finished": len(finished),
        "successful": len(successful),
        "success_rate": round(len(successful) / len(finished), 3) if finished else None,
        "first_attempt_success_rate": (
            round(sum(r.attempts == 1 for r in successful) / len(finished), 3)
            if finished
            else None
        ),
        "average_attempts": round(mean(attempted), 2) if attempted else None,
        "median_seconds": _percentile(durations, 0.5),
        "p95_seconds": _percentile(durations, 0.95),
        "input_tokens": sum(r.input_tokens for r in records),
        "output_tokens": sum(r.output_tokens for r in records),
        "estimated_cost": round(sum(costs), 4) if costs else None,
    }


def _grouped(records: list[RunRecord], key) -> dict:
    groups: dict = {}

    for record in records:
        groups.setdefault(key(record), []).append(record)

    return {name: _summary(group) for name, group in sorted(groups.items())}


def summarize_runs(records: Iterable[RunRecord]) -> dict:
    records = list(records)
    return {
        "totals": _summary(records),
        "by_day": _grouped(records, lambda r: r.started_at.date().isoformat()),
        "by_project": _grouped(records, lambda r: r.project_id),
        "failures": dict(
            Counter(r.failure_category for r in records if r.failure_category).most_common()
        ),
    }


def to_csv(records: Iterable[RunRecord]) -> str:
    """One row per run. Holds no free text, so spreadsheets cannot be injected."""

    names = [f.name for f in fields(RunRecord)]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=names, lineterminator="\n")
    writer.writeheader()

    for record in records:
        writer.writerow({**asdict(record), "started_at": record.started_at.isoformat()})

    return buffer.getvalue()
