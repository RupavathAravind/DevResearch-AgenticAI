from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CodeChunk, Repository
from app.services import index_service

router = APIRouter(prefix="/projects/{project_id}/index", tags=["Indexing"])


def _repository(db: Session, project_id: int) -> Repository:
    repository = db.scalar(
        select(Repository).where(Repository.project_id == project_id)
    )

    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository not found")

    return repository


def _status(db: Session, repository: Repository) -> dict:
    files, chunks = db.execute(
        select(func.count(func.distinct(CodeChunk.file_path)), func.count()).where(
            CodeChunk.repository_id == repository.id
        )
    ).one()
    return {
        "status": repository.index_status,
        "indexed": chunks > 0,
        "files": files,
        "chunks": chunks,
        "last_run": repository.index_stats,
        "error": repository.index_error,
    }


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def index_repository(project_id: int, db: Session = Depends(get_db)) -> dict:
    """Start indexing in the background. Poll GET .../index/status."""

    repository = _repository(db, project_id)

    if repository.status != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "Clone the repository first")

    if index_service.has_active_run(db, project_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Wait for the agent run to finish")

    if not index_service.claim(db, repository.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Indexing is already in progress")

    index_service.executor.submit(index_service.execute, repository.id)
    db.refresh(repository)
    return _status(db, repository)


@router.get("/status")
def index_status(project_id: int, db: Session = Depends(get_db)) -> dict:
    return _status(db, _repository(db, project_id))
