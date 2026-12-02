"""Turns per-task records into the headline numbers."""

from statistics import mean


def summarize(records: list[dict]) -> dict:
    if not records:
        return {"tasks": 0}

    total = len(records)
    solved = [r for r in records if r["solved"]]
    costs = [r["cost"] for r in records if r["cost"] is not None]

    return {
        "tasks": total,
        "success_rate": round(len(solved) / total, 3),
        "test_pass_rate": round(sum(r["tests_passed"] for r in records) / total, 3),
        "first_attempt_success": round(
            sum(r["solved"] and r["iterations"] == 1 for r in records) / total, 3
        ),
        "average_iterations": round(mean(r["iterations"] for r in records), 2),
        "average_seconds": round(mean(r["seconds"] for r in records), 1),
        "regression_rate": round(sum(r["regression"] for r in records) / total, 3),
        "tokens": sum(r["tokens"] for r in records),
        "cost_per_success": (
            round(sum(costs) / len(solved), 4) if solved and costs else None
        ),
        "failure_categories": _count(r["failure"] for r in records if r["failure"]),
    }


def _count(values) -> dict:
    counts: dict[str, int] = {}

    for value in values:
        counts[value] = counts.get(value, 0) + 1

    return counts


def markdown_table(results: dict[str, dict]) -> str:
    columns = [
        "success_rate",
        "first_attempt_success",
        "regression_rate",
        "average_iterations",
        "average_seconds",
        "tokens",
    ]
    lines = [
        "| mode | " + " | ".join(columns) + " |",
        "|---" * (len(columns) + 1) + "|",
    ]
    lines += [
        f"| {mode} | " + " | ".join(str(summary.get(c)) for c in columns) + " |"
        for mode, summary in results.items()
    ]
    return "\n".join(lines) + "\n"
