from datetime import UTC, datetime, timedelta

from app.services.analytics import summarize_runs, to_csv, to_record

START = datetime(2026, 12, 1, 10, tzinfo=UTC)


def record(run_id, status, seconds=10, attempts=1, category=None, day=0, project=1):
    started = START + timedelta(days=day)
    return to_record(
        run_id,
        project,
        status,
        started,
        started + timedelta(seconds=seconds) if seconds is not None else None,
        attempts,
        {
            "usage": {"input_tokens": 100, "output_tokens": 10, "estimated_cost": 0.5},
            "test_results": [{"passed": status != "failed", "category": category}],
        },
    )


def test_summary():
    report = summarize_runs(
        [
            record(1, "completed", 10),
            record(2, "awaiting_approval", 20, attempts=2),
            record(3, "failed", 90, attempts=3, category="TIMEOUT", day=1),
            record(4, "error", 5, attempts=0, day=1, project=2),
            record(5, "running", None),
        ]
    )
    totals = report["totals"]

    assert (totals["runs"], totals["finished"], totals["successful"]) == (5, 4, 2)
    assert totals["success_rate"] == 0.5
    assert totals["first_attempt_success_rate"] == 0.25
    assert totals["average_attempts"] == 2
    assert (totals["median_seconds"], totals["p95_seconds"]) == (10, 90)
    assert totals["input_tokens"] == 500
    assert report["failures"] == {"TIMEOUT": 1, "AGENT_ERROR": 1}
    assert list(report["by_day"]) == ["2026-12-01", "2026-12-02"]
    assert report["by_project"][2]["successful"] == 0


def test_empty_summary():
    totals = summarize_runs([])["totals"]

    assert totals["success_rate"] is None
    assert totals["p95_seconds"] is None


def test_missing_result_is_tolerated():
    row = to_record(1, 1, "failed", START, None, None, None)

    assert row.failure_category == "NO_CHANGES"


def test_csv_has_one_row_per_run():
    lines = to_csv([record(1, "completed")]).splitlines()

    assert lines[0].startswith("run_id,project_id,status")
    assert lines[1].startswith("1,1,completed,2026-12-01T10:00:00+00:00")
