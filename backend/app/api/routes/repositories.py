import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.api.schemas.repository import (
    RepositoryCreate,
    RepositoryResponse,
)
from app.config import get_settings
from app.database import get_db
from app.models.project import Project
from app.models.repository import Repository
from app.services import index_service
from app.tools.git import GitError, GitService, parse_github_url, validate_branch

router = APIRouter(
    prefix="/projects/{project_id}/repository",
    tags=["Repositories"],
)


@router.post(
    "",
    response_model=RepositoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_repository(
    project_id: int,
    repository_data: RepositoryCreate,
    db: Session = Depends(get_db),
) -> Repository:

    # 1. Check that the project exists
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    # 2. Check whether the project already has a repository
    existing_repository = (
        db.query(Repository)
        .filter(Repository.project_id == project_id)
        .first()
    )

    if existing_repository is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Project already has a repository",
        )

    try:
        parse_github_url(repository_data.github_url)
        if repository_data.default_branch:
            validate_branch(repository_data.default_branch)
    except GitError as exc:
        raise HTTPException(422, str(exc)) from exc

    # 3. Create repository
    repository = Repository(
        project_id=project_id,
        github_url=repository_data.github_url,
        # Empty means "detect it when cloning".
        default_branch=repository_data.default_branch or "",
        status="not_cloned",
    )

    # 4. Save it
    db.add(repository)
    db.commit()
    db.refresh(repository)

    return repository


@router.get(
    "",
    response_model=RepositoryResponse,
)
def get_repository(
    project_id: int,
    db: Session = Depends(get_db),
) -> Repository:

    # Check that project exists
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    # Find repository
    repository = (
        db.query(Repository)
        .filter(Repository.project_id == project_id)
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found",
        )

    return repository

@router.post(
    "/clone",
    response_model=RepositoryResponse,
)
def clone_repository(
    project_id: int,
    db: Session = Depends(get_db),
) -> Repository:
    repository = (
        db.query(Repository)
        .filter(Repository.project_id == project_id)
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found",
        )

    if repository.status == "ready":
        return repository

    # Claim the clone atomically so concurrent requests cannot collide.
    claimed = db.execute(
        update(Repository)
        .where(Repository.id == repository.id, Repository.status != "cloning")
        .values(status="cloning")
    ).rowcount
    db.commit()

    if not claimed:
        raise HTTPException(status.HTTP_409_CONFLICT, "Clone already in progress")

    db.refresh(repository)
    git_service = GitService()
    # Remove anything left behind by an interrupted earlier attempt.
    shutil.rmtree(
        git_service.workspace_root / f"project_{project_id}" / "repository",
        ignore_errors=True,
    )

    try:
        repository_path = git_service.clone_repository(
            repository.github_url,
            project_id,
            branch=repository.default_branch or None,
            token=get_settings().github_token,
        )

        repository.local_path = str(repository_path)
        repository.commit_sha = git_service.get_commit_sha(repository_path)
        repository.default_branch = git_service.current_branch(repository_path)
        repository.status = "ready"

        db.commit()
        db.refresh(repository)

        return repository

    except (GitError, OSError) as exc:
        repository.status = "failed"
        db.commit()

        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post("/sync", response_model=RepositoryResponse)
def sync_repository(
    project_id: int,
    db: Session = Depends(get_db),
) -> Repository:
    """Pull the latest commits. Re-index afterwards to update search."""

    repository = (
        db.query(Repository)
        .filter(Repository.project_id == project_id)
        .first()
    )

    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository not found")

    if repository.index_status == "indexing" or index_service.has_active_run(db, project_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Repository is in use")

    claimed = db.execute(
        update(Repository)
        .where(Repository.id == repository.id, Repository.status == "ready")
        .values(status="cloning")
    ).rowcount
    db.commit()

    if not claimed:
        raise HTTPException(status.HTTP_409_CONFLICT, "Clone the repository first")

    db.refresh(repository)

    try:
        repository.commit_sha = GitService().update_repository(
            Path(repository.local_path),
            repository.default_branch,
            token=get_settings().github_token,
        )
    except (GitError, OSError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    finally:
        # The previous checkout is still usable even if the fetch failed.
        repository.status = "ready"
        db.commit()

    db.refresh(repository)
    return repository
