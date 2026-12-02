from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CodeChunk, Repository
from app.services.code_indexer import CodeIndexer

router = APIRouter(prefix="/projects/{project_id}/index", tags=["Indexing"])


def _repository(db: Session, project_id: int) -> Repository:
    repository = db.scalar(
        select(Repository).where(Repository.project_id == project_id)
    )

    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository not found")

    return repository


@router.post("")
def index_repository(project_id: int, db: Session = Depends(get_db)) -> dict:
    repository = _repository(db, project_id)

    if repository.status != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "Clone the repository first")

    try:
        return asdict(CodeIndexer(db).index_repository(repository))
    except ImportError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Install requirements-embeddings.txt or set EMBEDDING_PROVIDER=hash",
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get("/status")
def index_status(project_id: int, db: Session = Depends(get_db)) -> dict:
    repository = _repository(db, project_id)
    files, chunks = db.execute(
        select(func.count(func.distinct(CodeChunk.file_path)), func.count()).where(
            CodeChunk.repository_id == repository.id
        )
    ).one()
    return {"indexed": chunks > 0, "files": files, "chunks": chunks}
