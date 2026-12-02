"""Starts agent runs, records their progress and publishes approved patches."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agent_settings import AgentSettings
from app.agents.report import pull_request_body
from app.agents.runner import execute_run
from app.agents.state import Event, RunState
from app.database import SessionLocal
from app.llm.client import LLM, HTTPClient
from app.models import AgentEvent, AgentRun, Repository, Task
from app.services.code_search import CodeSearchService
from app.tools.git import GitService
from app.tools.github import GitHubClient
from app.tools.web_research import WebResearcher

logger = logging.getLogger(__name__)

ACTIVE = ("queued", "running", "publishing")

# One run at a time keeps resource use predictable on a laptop.
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-run")


class RunError(Exception):
    """A request that is not valid in the current state."""


def create_run(db: Session, task: Task) -> AgentRun:
    active = db.scalar(
        select(AgentRun.id).where(
            AgentRun.task_id == task.id, AgentRun.status.in_(ACTIVE)
        )
    )

    if active:
        raise RunError(f"Run {active} is already in progress for this task.")

    run = AgentRun(task_id=task.id, status="queued")
    task.status = "in_progress"
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def recover_interrupted(db: Session) -> None:
    """Runs and clones cannot survive a restart, so mark them as failed."""

    db.execute(
        update(AgentRun)
        .where(AgentRun.status.in_(("queued", "running")))
        .values(status="error", error="Interrupted by a server restart.")
    )
    db.execute(
        update(AgentRun)
        .where(AgentRun.status == "publishing")
        .values(status="awaiting_approval")
    )
    db.execute(
        update(Repository).where(Repository.status == "cloning").values(status="failed")
    )
    db.execute(
        update(Repository)
        .where(Repository.index_status == "indexing")
        .values(index_status="failed", index_error="Interrupted by a server restart.")
    )
    db.commit()


def _record(run_id: int, event: Event) -> None:
    with SessionLocal() as db:
        db.add(
            AgentEvent(
                run_id=run_id,
                agent=event.agent,
                event_type=event.event_type,
                message=event.message.replace("\x00", ""),
                data=event.data,
            )
        )
        db.commit()


def _strip_nul(value):
    """PostgreSQL JSON cannot hold NUL characters, which test output may contain."""

    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_strip_nul(v) for v in value]
    if isinstance(value, dict):
        return {k: _strip_nul(v) for k, v in value.items()}
    return value


def execute(run_id: int, llm: LLM | None = None, sandbox=None) -> None:
    """Background job for one run."""

    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)

        if run is None or run.status != "queued":
            return

        run.status = "running"
        db.commit()

        try:
            task = db.get(Task, run.task_id)
            repository = db.scalar(
                select(Repository).where(Repository.project_id == task.project_id)
            )
            git = GitService()
            workspace = (
                git.workspace_root / f"project_{task.project_id}" / f"run_{run.id}"
            )
            run.branch = f"devresearch/task-{task.id}-run-{run.id}"
            run.base_commit = git.create_task_workspace(
                Path(repository.local_path), workspace, run.branch
            )
            run.workspace_path = str(workspace)
            db.commit()

            settings = AgentSettings.from_env()
            search = CodeSearchService(db)
            state = execute_run(
                RunState(task.title, task.description),
                workspace,
                llm or HTTPClient.from_env(),
                lambda query: search.search(repository.id, query, limit=8),
                settings,
                sandbox=sandbox,
                researcher=WebResearcher() if settings.research_enabled else None,
                emit=lambda event: _record(run_id, event),
            )
            # Close the read transaction left open by searches (and clear it if
            # one of them failed) before saving the outcome.
            db.rollback()

            run.status = state.status
            run.iterations = state.iteration
            run.result = _strip_nul(state.to_dict())
            run.error = "\n".join(state.errors).replace("\x00", "") or None
            task.status = state.status
        except Exception as exc:
            logger.exception("Run %s failed", run_id)
            db.rollback()
            run = db.get(AgentRun, run_id)
            run.status = "error"
            run.error = f"{type(exc).__name__}: {exc}"
            db.get(Task, run.task_id).status = "error"

        run.completed_at = datetime.now(UTC)
        db.commit()


def _claim(db: Session, run_id: int, allowed: tuple[str, ...], new: str) -> AgentRun:
    """Change status atomically so two requests cannot both act on a run."""

    changed = db.execute(
        update(AgentRun)
        .where(AgentRun.id == run_id, AgentRun.status.in_(allowed))
        .values(status=new)
    ).rowcount
    db.commit()

    if not changed:
        raise RunError(f"Run is not in a state that allows this ({', '.join(allowed)}).")

    return db.get(AgentRun, run_id)


def reject(db: Session, run_id: int) -> AgentRun:
    run = _claim(db, run_id, ("awaiting_approval", "rejected_by_review"), "rejected")
    db.get(Task, run.task_id).status = "rejected"
    db.commit()
    return run


def approve(
    db: Session,
    run_id: int,
    token: str | None,
    github: GitHubClient | None = None,
    git: GitService | None = None,
) -> AgentRun:
    """Commit, push and open a pull request. Only reachable by a human request."""

    if not token:
        raise RunError("Set GITHUB_TOKEN to create pull requests.")

    run = _claim(db, run_id, ("awaiting_approval",), "publishing")

    try:
        task = db.get(Task, run.task_id)
        repository = db.scalar(
            select(Repository).where(Repository.project_id == task.project_id)
        )
        git = git or GitService()
        workspace = Path(run.workspace_path)
        files = run.result["changed_files"]

        # What gets published must be exactly what the human reviewed.
        current = git.diff(workspace, files, base=run.base_commit)

        if current.replace("\x00", "") != run.result["diff"]:
            raise RunError("The workspace changed after review; start a new run.")

        if git.get_commit_sha(workspace) == run.base_commit:
            git.commit(workspace, files, f"devresearch: {task.title}")

        git.push(workspace, repository.github_url, run.branch, token)
        run.pr_url = (github or GitHubClient(token)).create_pull_request(
            repository.github_url,
            head=run.branch,
            base=repository.default_branch,
            title=task.title,
            body=pull_request_body(run.result),
        )
        run.status = "completed"
        run.error = None
        task.status = "completed"
        db.commit()
        return run
    except Exception as exc:
        db.rollback()
        run = db.get(AgentRun, run_id)
        run.status = "awaiting_approval"
        run.error = str(exc)
        db.commit()
        raise RunError(str(exc)) from exc
