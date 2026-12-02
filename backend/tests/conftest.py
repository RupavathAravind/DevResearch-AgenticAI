import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.execution.sandbox import evaluate  # noqa: E402
from app.llm.client import Completion  # noqa: E402


class ScriptedLLM:
    """Returns canned replies, chosen by which role is asking."""

    ROLES = {
        "engineering specification": "requirements",
        "web search queries": "research_queries",
        "research report": "research",
        "implementation plan": "planner",
        "smallest correct change": "coder",
        "focused pytest tests": "tester",
        "root cause": "failure",
        "Review the diff": "reviewer",
    }

    def __init__(self, replies: dict[str, list]):
        self.replies = {k: list(v) for k, v in replies.items()}
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str) -> Completion:
        role_text = system.split("Your role: ")[1].split("\n")[0]
        role = next(v for k, v in self.ROLES.items() if k in role_text)
        self.calls.append((role, prompt))
        queue = self.replies[role]
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return Completion(text, input_tokens=100, output_tokens=20)


class LocalSandbox:
    """Runs pytest directly. For trusted test fixtures only."""

    def run_tests(self, repository):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"],
            cwd=repository,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return evaluate(result.returncode, result.stdout + result.stderr, 0.1)


def git(path: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=path,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def sample_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "sample"
    (repo / "tests").mkdir(parents=True)
    (repo / "settings.py").write_text("SESSION_TIMEOUT = 1200\n")
    (repo / "auth.py").write_text(
        "from settings import SESSION_TIMEOUT\n\n\n"
        "def session_expired(age):\n    return age > SESSION_TIMEOUT\n"
    )
    (repo / "tests" / "__init__.py").write_text("")
    (repo / "tests" / "test_auth.py").write_text(
        "from auth import session_expired\n\n\n"
        "def test_fresh_session():\n    assert not session_expired(10)\n"
    )
    git(repo, "init", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "init")
    return repo


def edit(search: str, replace: str, path: str = "settings.py") -> dict:
    return {
        "explanation": f"set {replace}",
        "edits": [{"path": path, "search": search, "replace": replace}],
    }


NEW_TEST = {
    "explanation": "regression test",
    "new_files": [
        {
            "path": "tests/test_timeout.py",
            "content": "from auth import session_expired\n\n\n"
            "def test_hour_long_session():\n    assert not session_expired(3000)\n",
        }
    ],
}

APPROVE = {"decision": "APPROVE", "score": 9, "security_risk": "low", "issues": []}


@pytest.fixture
def replies() -> dict[str, list]:
    return {
        "requirements": [
            {
                "summary": "Sessions must last an hour",
                "acceptance_criteria": ["age 3000 is valid"],
                "search_queries": ["session timeout"],
            }
        ],
        "research_queries": [{"queries": ["session timeout"]}],
        "research": [
            {"problem": "p", "recommended_solution": "raise it", "confidence": "low"}
        ],
        "planner": [{"steps": [{"id": 1, "description": "edit", "files": ["settings.py"]}]}],
        "coder": [edit("= 1200", "= 3600")],
        "tester": [NEW_TEST],
        "failure": [{"root_cause": "value too low", "recommended_change": "use 3600"}],
        "reviewer": [APPROVE],
    }
