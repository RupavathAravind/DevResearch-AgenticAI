import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.agent_settings import AgentSettings  # noqa: E402
from conftest import LocalSandbox  # noqa: E402
from evaluation import runner  # noqa: E402
from evaluation.metrics import summarize  # noqa: E402

DATASET = ROOT / "evaluation" / "datasets" / "sample"


def test_dataset_is_valid():
    tasks = json.loads((DATASET / "tasks.json").read_text())

    assert runner.validate(DATASET, tasks, LocalSandbox())


def test_modes_are_valid_settings():
    for overrides in runner.MODES.values():
        AgentSettings(**overrides)


def test_summary():
    record = {
        "solved": True, "regression": False, "tests_passed": True, "failure": None,
        "iterations": 1, "seconds": 2.0, "tokens": 10, "cost": 0.5,
    }
    failed = {**record, "solved": False, "iterations": 3, "failure": "TIMEOUT"}
    summary = summarize([record, failed])

    assert summary["success_rate"] == 0.5
    assert summary["average_iterations"] == 2
    assert summary["cost_per_success"] == 1.0
    assert summary["failure_categories"] == {"TIMEOUT": 1}
