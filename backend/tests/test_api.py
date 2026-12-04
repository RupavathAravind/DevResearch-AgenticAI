"""
End-to-end API test against a real PostgreSQL + pgvector database.

Runs in CI. Locally:  docker compose up -d && alembic upgrade head
                      TEST_DATABASE=1 pytest
Point DATABASE_URL at a disposable database: the test writes rows into it.
"""

import json
import os

import pytest

if not os.getenv("TEST_DATABASE"):
    pytest.skip("set TEST_DATABASE=1 to run database tests", allow_module_level=True)

os.environ["EMBEDDING_PROVIDER"] = "hash"

from fastapi.testclient import TestClient  # noqa: E402

from app.api.routes.intelligence import get_llm  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.llm.client import Completion  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Repository  # noqa: E402
from app.services import index_service, report_service, run_service  # noqa: E402
from app.tools.git import GitService  # noqa: E402
from conftest import LocalSandbox, ScriptedLLM  # noqa: E402

URL = "https://github.com/example/sample"


class FakeGit(GitService):
    pushed: list = []

    def push(self, repository_path, url, branch, token):
        self.pushed.append((url, branch))


class FakeGitHub:
    def create_pull_request(self, url, head, base, title, body):
        assert base == "main" and "settings.py" in body
        return "https://github.com/example/sample/pull/1"


def test_full_flow(sample_repo, replies, tmp_path, monkeypatch):
    monkeypatch.setenv("DEVRESEARCH_WORKSPACES", str(tmp_path / "workspaces"))
    monkeypatch.setenv("RESEARCH_ENABLED", "false")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setenv("LLM_API_KEY", "fake")
    llm = ScriptedLLM(replies)
    monkeypatch.setattr(
        run_service.executor,
        "submit",
        lambda fn, run_id: fn(run_id, llm=llm, sandbox=LocalSandbox()),
    )

    monkeypatch.setattr(index_service.executor, "submit", lambda fn, repo_id: fn(repo_id))

    with TestClient(app) as client:
        assert client.post("/projects", json={"name": "x", "github_url": "file:///"}).status_code == 422
        project = client.post("/projects", json={"name": "s", "github_url": URL}).json()
        base = f"/projects/{project['id']}"
        assert client.post(f"{base}/repository", json={"github_url": URL}).status_code == 201

        # Cloning needs the network, so point at a local fixture instead.
        with SessionLocal() as db:
            repository = db.query(Repository).filter_by(project_id=project["id"]).one()
            repository.local_path = str(sample_repo)
            repository.status = "ready"
            repository.default_branch = "main"
            db.commit()

        assert client.post(f"{base}/index").status_code == 202
        first = client.get(f"{base}/index/status").json()
        assert first["status"] == "indexed", first["error"]
        assert first["last_run"]["chunks_created"] == first["chunks"] > 0

        # Unchanged files are not embedded again; changed and deleted ones are handled.
        client.post(f"{base}/index")
        again = client.get(f"{base}/index/status").json()
        assert again["last_run"]["chunks_created"] == 0
        assert again["chunks"] == first["chunks"]

        (sample_repo / "extra.py").write_text("EXTRA = 1\n")
        client.post(f"{base}/index")
        assert client.get(f"{base}/index/status").json()["files"] == first["files"] + 1
        (sample_repo / "extra.py").unlink()
        client.post(f"{base}/index")
        removed = client.get(f"{base}/index/status").json()
        assert removed["last_run"]["files_removed"] == 1
        assert removed["chunks"] == first["chunks"]
        found = client.post(f"{base}/search", json={"query": "SESSION_TIMEOUT"}).json()
        assert found["results"]

        # Codebase questions, statistics and the report task.
        class Answering:
            def complete(self, system, prompt):
                return Completion(json.dumps({"answer": "In settings [1].", "citations": [1]}), 10, 5)

        app.dependency_overrides[get_llm] = Answering
        monkeypatch.setattr(report_service.executor, "submit", lambda fn, *args: fn(*args))
        try:
            answer = client.post(f"{base}/ask", json={"question": "SESSION_TIMEOUT"}).json()
            assert answer["grounded"] and answer["citations"][0]["file_path"]
            assert client.post(f"{base}/ask", json={"question": "  "}).status_code == 422
            assert client.get(f"{base}/codebase-stats").json()["files"] == removed["files"]

            started = client.post(f"{base}/analyze")
            assert started.status_code == 202
            report = client.get(f"/reports/{started.json()['id']}").json()
            assert report["status"] == "completed", report["error"]
            assert len(report["result"]["findings"]) == 5
            assert client.get(f"{base}/reports").json()[0]["id"] == report["id"]
            assert "settings" in client.get(f"/reports/{report['id']}/markdown").text

            custom = client.post(f"{base}/analyze", json={"questions": ["One?"]}).json()
            assert len(client.get(f"/reports/{custom['id']}").json()["result"]["findings"]) == 1
        finally:
            app.dependency_overrides.clear()

        task = client.post(
            "/tasks", json={"project_id": project["id"], "title": "Fix timeout"}
        ).json()
        run_id = client.post(f"/tasks/{task['id']}/run").json()["id"]

        run = client.get(f"/runs/{run_id}").json()
        assert run["status"] == "awaiting_approval", run["error"]
        assert "3600" in client.get(f"/runs/{run_id}/diff").json()["diff"]
        events = client.get(f"/runs/{run_id}/events").json()
        assert events
        assert client.get(f"/runs/{run_id}/events?after={events[-1]['id']}").json() == []

        # No pull request without a token, and the run stays approvable.
        monkeypatch.setattr("app.api.routes.runs.get_settings", lambda: type("S", (), {"github_token": None})())
        assert client.post(f"/runs/{run_id}/approve").status_code == 409
        assert client.get(f"/runs/{run_id}").json()["status"] == "awaiting_approval"

        with SessionLocal() as db:
            approved = run_service.approve(db, run_id, "token", FakeGitHub(), FakeGit())
            assert approved.status == "completed"
            assert approved.pr_url.endswith("/pull/1")

            with pytest.raises(run_service.RunError):
                run_service.approve(db, run_id, "token", FakeGitHub(), FakeGit())

        assert FakeGit.pushed == [(URL, run["branch"])]
        assert client.post(f"/runs/{run_id}/reject").status_code == 409
        assert client.get("/stats").json()["runs"] >= 1
        report = client.get(f"/analytics?project_id={project['id']}").json()
        assert report["totals"]["successful"] == 1
        assert report["totals"]["input_tokens"] > 0
        export = client.get(f"/analytics/runs.csv?project_id={project['id']}")
        assert export.headers["content-type"].startswith("text/csv")
        assert len(export.text.strip().splitlines()) == 2
        assert "DevResearch" in client.get("/").text
