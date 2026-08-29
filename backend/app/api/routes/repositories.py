from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.schemas.repository import (
    RepositoryCreate,
    RepositoryResponse,
)
from app.database import get_db
from app.models.project import Project
from app.models.repository import Repository

from app.tools.git import GitError, GitService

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

    # 3. Create repository
    repository = Repository(
        project_id=project_id,
        github_url=repository_data.github_url,
        default_branch=repository_data.default_branch,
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

    repository.status = "cloning"
    db.commit()
    db.refresh(repository)

    git_service = GitService()

    try:
        repository_path = git_service.clone_repository(
            repository.github_url,
            project_id,
        )

        commit_sha = git_service.get_commit_sha(
            repository_path,
        )

        repository.local_path = str(repository_path)
        repository.commit_sha = commit_sha
        repository.status = "ready"

        db.commit()
        db.refresh(repository)

        return repository

    except GitError as exc:
        repository.status = "failed"
        db.commit()

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc