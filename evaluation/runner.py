"""
Benchmark the agent.

    python -m evaluation.runner --validate                 # check the dataset, no LLM
    python -m evaluation.runner --modes baseline full      # needs LLM_* settings

A task counts as solved only if hidden tests, which the agent never sees, pass.
"""

import argparse
import json
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.agent_settings import AgentSettings  # noqa: E402
from app.agents.runner import execute_run  # noqa: E402
from app.agents.state import RunState  # noqa: E402
from app.cli import build_index  # noqa: E402
from app.execution.sandbox import DockerSandbox  # noqa: E402
from app.llm.client import HTTPClient  # noqa: E402
from app.tools.filesystem import Workspace  # noqa: E402
from app.tools.git import GitService, run_git  # noqa: E402
from app.tools.web_research import WebResearcher  # noqa: E402
from evaluation.metrics import markdown_table, summarize  # noqa: E402

# Each mode adds one capability, so their effect can be compared.
_OFF = {
    "retrieval_enabled": False,
    "planning_enabled": False,
    "research_enabled": False,
    "review_enabled": False,
    "generate_tests": False,
    "max_iterations": 1,
}
MODES = {
    "baseline": _OFF,
    "rag": {**_OFF, "retrieval_enabled": True},
    "planning": {**_OFF, "retrieval_enabled": True, "planning_enabled": True},
    "full": {},
}


def make_repository(dataset: Path, folder: Path) -> Path:
    repo = folder / "source"
    shutil.copytree(
        dataset / "repo", repo, ignore=shutil.ignore_patterns("__pycache__")
    )
    run_git(["init", "-b", "main"], cwd=repo)
    run_git(["add", "-A"], cwd=repo)
    run_git(
        ["-c", "user.name=eval", "-c", "user.email=eval@localhost", "commit", "-m", "init"],
        cwd=repo,
    )
    return repo


def check(sandbox, workspace: Path, hidden: Path, generated: list[str]) -> tuple[bool, bool]:
    """Return (solved, regression) judged without the agent's own tests."""

    with tempfile.TemporaryDirectory() as temporary:
        copy = Path(temporary) / "repo"
        shutil.copytree(workspace, copy)

        for path in generated:
            (copy / path).unlink(missing_ok=True)

        regression = not sandbox.run_tests(copy).passed
        shutil.copy(hidden, copy / "tests" / "test_hidden_check.py")
        return sandbox.run_tests(copy).passed, regression


def validate(dataset: Path, tasks: list[dict], sandbox) -> bool:
    """Hidden tests must fail before the reference solution and pass after it."""

    ok = True

    for task in tasks:
        with tempfile.TemporaryDirectory() as temporary:
            repo = make_repository(dataset, Path(temporary))
            hidden = dataset / "hidden" / f"{task['id']}.py"
            before, broken = check(sandbox, repo, hidden, [])
            edits = json.loads((dataset / "solutions" / f"{task['id']}.json").read_text())
            Workspace(repo).apply([tuple(e) for e in edits], [])
            after, regression = check(sandbox, repo, hidden, [])
            valid = not before and not broken and after and not regression
            ok &= valid
            print(f"{task['id']}: {'valid' if valid else 'INVALID'}")

    return ok


def run_task(dataset: Path, task: dict, settings: AgentSettings, llm) -> dict:
    with tempfile.TemporaryDirectory() as temporary:
        source = make_repository(dataset, Path(temporary))
        workspace = Path(temporary) / "workspace"
        GitService().create_task_workspace(source, workspace, "devresearch/eval")
        sandbox = DockerSandbox(settings.sandbox)
        started = time.monotonic()
        state = execute_run(
            RunState(task["title"], task["description"]),
            workspace,
            llm,
            build_index(workspace).search,
            settings,
            sandbox=sandbox,
            researcher=WebResearcher() if settings.research_enabled else None,
        )
        seconds = time.monotonic() - started
        solved, regression = check(
            sandbox, workspace, dataset / "hidden" / f"{task['id']}.py", state.test_files
        )
        last = state.test_results[-1] if state.test_results else {}

        return {
            "id": task["id"],
            "difficulty": task["difficulty"],
            "status": state.status,
            "solved": solved,
            "regression": regression,
            "tests_passed": bool(last.get("passed")),
            "failure": last.get("category") or ("AGENT_ERROR" if state.status == "error" else None),
            "iterations": state.iteration,
            "seconds": seconds,
            "tokens": state.usage.get("input_tokens", 0) + state.usage.get("output_tokens", 0),
            "cost": state.usage.get("estimated_cost"),
            "errors": state.errors,
        }


def main() -> int:
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))

    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=ROOT / "evaluation/datasets/sample")
    parser.add_argument("--modes", nargs="+", choices=MODES, default=["full"])
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args()

    tasks = json.loads((args.dataset / "tasks.json").read_text())
    base = AgentSettings.from_env()

    try:
        if args.validate:
            return 0 if validate(args.dataset, tasks, DockerSandbox(base.sandbox)) else 1

        llm = HTTPClient.from_env()
        report: dict = {"records": {}, "summary": {}, "by_difficulty": {}}

        for mode in args.modes:
            records = []

            for task in tasks:
                record = run_task(args.dataset, task, replace(base, **MODES[mode]), llm)
                records.append(record)
                print(f"[{mode}] {task['id']}: solved={record['solved']}", flush=True)

            report["records"][mode] = records
            report["summary"][mode] = summarize(records)
            report["by_difficulty"][mode] = {
                level: summarize([r for r in records if r["difficulty"] == level])
                for level in sorted({r["difficulty"] for r in records})
            }
    except Exception as exc:  # report configuration problems without a traceback
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    output = ROOT / "evaluation" / "reports"
    output.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (output / f"{stamp}.json").write_text(json.dumps(report, indent=2))
    table = markdown_table(report["summary"])
    (output / f"{stamp}.md").write_text(table)
    print("\n" + table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
