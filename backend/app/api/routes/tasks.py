from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas.task import RunResponse, TaskCreate, TaskResponse
from app.config import get_settings
from app.database import get_db
from app.llm.client import HTTPClient, LLMError
from app.models import CodeChunk, Project, Repository, Task
from app.services import run_service
from app.tools.git import GitError
from app.tools.github import GitHubClient, GitHubError

router = APIRouter(prefix="/tasks", tags=["Tasks"])


def _get_task(db: Session, task_id: int) -> Task:
    task = db.get(Task, task_id)

    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")

    return task


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_task(data: TaskCreate, db: Session = Depends(get_db)) -> Task:
    project = db.get(Project, data.project_id)

    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")

    title, description = (data.title or "").strip(), data.description

    if data.issue_number is not None:
        try:
            issue_title, body = GitHubClient(get_settings().github_token).get_issue(
                project.github_url, data.issue_number
            )
        except (GitHubError, GitError) as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

        title = title or issue_title
        description = description or body

    task = Task(
        project_id=project.id,
        title=title[:255],
        description=(description or title).replace("\x00", "")[:20_000],
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.get("", response_model=list[TaskResponse])
def list_tasks(db: Session = Depends(get_db)) -> list[Task]:
    return list(db.scalars(select(Task).order_by(Task.id.desc())))


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(task_id: int, db: Session = Depends(get_db)) -> Task:
    return _get_task(db, task_id)


@router.post(
    "/{task_id}/run", response_model=RunResponse, status_code=status.HTTP_202_ACCEPTED
)
def start_run(task_id: int, db: Session = Depends(get_db)):
    task = _get_task(db, task_id)
    repository = db.scalar(
        select(Repository).where(Repository.project_id == task.project_id)
    )

    if repository is None or repository.status != "ready":
        raise HTTPException(status.HTTP_409_CONFLICT, "Clone the repository first")

    if repository.index_status == "indexing":
        raise HTTPException(status.HTTP_409_CONFLICT, "Indexing is still in progress")

    if not db.scalar(
        select(CodeChunk.id).where(CodeChunk.repository_id == repository.id).limit(1)
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "Index the repository first")

    try:
        HTTPClient.from_env()
    except LLMError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    try:
        run = run_service.create_run(db, task)
    except run_service.RunError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    run_service.executor.submit(run_service.execute, run.id)
    return run
