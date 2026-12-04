"""Runs indexing in the background and keeps track of its status."""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from time import monotonic

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import AgentRun, Repository, Task
from app.services.code_indexer import CodeIndexer

logger = logging.getLogger(__name__)

# Separate from agent runs, so a long run does not block indexing other projects.
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="indexer")


def has_active_run(db: Session, project_id: int) -> bool:
    return (
        db.scalar(
            select(AgentRun.id)
            .join(Task, Task.id == AgentRun.task_id)
            .where(Task.project_id == project_id, AgentRun.status.in_(("queued", "running")))
            .limit(1)
        )
        is not None
    )


def claim(db: Session, repository_id: int) -> bool:
    """Atomically mark a repository as being indexed."""

    changed = db.execute(
        update(Repository)
        .where(Repository.id == repository_id, Repository.index_status != "indexing")
        .values(index_status="indexing", index_error=None)
    ).rowcount
    db.commit()
    return bool(changed)


def execute(repository_id: int) -> None:
    with SessionLocal() as db:
        repository = db.get(Repository, repository_id)

        if repository is None:
            return

        started = monotonic()

        try:
            stats = CodeIndexer(db).index_repository(repository)
            repository.index_status = "indexed"
            repository.index_stats = {
                **asdict(stats),
                "seconds": round(monotonic() - started, 2),
                "commit": repository.commit_sha,
                "finished_at": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:
            logger.exception("Indexing repository %s failed", repository_id)
            db.rollback()
            repository = db.get(Repository, repository_id)
            repository.index_status = "failed"
            repository.index_error = (
                "Install requirements-embeddings.txt or set EMBEDDING_PROVIDER=hash"
                if isinstance(exc, ImportError)
                else f"{type(exc).__name__}: {exc}"
            ).replace("\x00", "")

        db.commit()
