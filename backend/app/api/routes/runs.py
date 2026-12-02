from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas.task import EventResponse, RunResponse
from app.config import get_settings
from app.database import get_db
from app.models import AgentEvent, AgentRun
from app.services import run_service

router = APIRouter(tags=["Runs"])


def _get_run(db: Session, run_id: int) -> AgentRun:
    run = db.get(AgentRun, run_id)

    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found")

    return run


@router.get("/stats")
def stats(db: Session = Depends(get_db)) -> dict:
    counts = dict(
        db.execute(select(AgentRun.status, func.count()).group_by(AgentRun.status)).all()
    )
    finished = sum(
        n for s, n in counts.items() if s not in {"queued", "running", "publishing"}
    )
    successful = sum(
        counts.get(s, 0) for s in ("awaiting_approval", "completed", "publishing")
    )
    return {
        "runs": sum(counts.values()),
        "by_status": counts,
        "success_rate": round(successful / finished, 3) if finished else None,
    }


@router.get("/runs", response_model=list[RunResponse])
def list_runs(db: Session = Depends(get_db)) -> list[AgentRun]:
    return list(db.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(50)))


@router.get("/runs/{run_id}", response_model=RunResponse)
def get_run(run_id: int, db: Session = Depends(get_db)) -> AgentRun:
    return _get_run(db, run_id)


@router.get("/runs/{run_id}/events", response_model=list[EventResponse])
def get_events(run_id: int, after: int = 0, db: Session = Depends(get_db)):
    """Poll with ?after=<last id> to follow a run as it happens."""

    _get_run(db, run_id)
    return list(
        db.scalars(
            select(AgentEvent)
            .where(AgentEvent.run_id == run_id, AgentEvent.id > after)
            .order_by(AgentEvent.id)
            .limit(500)
        )
    )


# URL name -> key in the stored run state
SECTIONS = {
    "research": "research",
    "plan": "plan",
    "diff": "diff",
    "tests": "test_results",
    "review": "review",
    "usage": "usage",
}


@router.get("/runs/{run_id}/{section}")
def get_section(run_id: int, section: str, db: Session = Depends(get_db)) -> dict:
    if section not in SECTIONS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown section")

    result = _get_run(db, run_id).result or {}
    return {section: result.get(SECTIONS[section])}


@router.post("/runs/{run_id}/approve", response_model=RunResponse)
def approve(run_id: int, db: Session = Depends(get_db)) -> AgentRun:
    """Human approval: commits, pushes the branch and opens a pull request."""

    _get_run(db, run_id)

    try:
        return run_service.approve(db, run_id, get_settings().github_token)
    except run_service.RunError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/runs/{run_id}/reject", response_model=RunResponse)
def reject(run_id: int, db: Session = Depends(get_db)) -> AgentRun:
    _get_run(db, run_id)

    try:
        return run_service.reject(db, run_id)
    except run_service.RunError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
