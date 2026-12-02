from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AgentRun, Task
from app.services.analytics import RunRecord, summarize_runs, to_csv, to_record

router = APIRouter(prefix="/analytics", tags=["Analytics"])


def _records(db: Session, days: int, project_id: int | None) -> list[RunRecord]:
    statement = (
        select(
            AgentRun.id,
            Task.project_id,
            AgentRun.status,
            AgentRun.started_at,
            AgentRun.completed_at,
            AgentRun.iterations,
            AgentRun.result,
        )
        .join(Task, Task.id == AgentRun.task_id)
        .where(AgentRun.started_at >= datetime.now(UTC) - timedelta(days=days))
        .order_by(AgentRun.id)
    )

    if project_id is not None:
        statement = statement.where(Task.project_id == project_id)

    # Stream rows: each stored result can be large.
    rows = db.execute(statement.execution_options(yield_per=100))
    return [to_record(*row) for row in rows]


@router.get("")
def analytics(
    days: int = Query(30, ge=1, le=365),
    project_id: int | None = None,
    db: Session = Depends(get_db),
) -> dict:
    return {"days": days, **summarize_runs(_records(db, days, project_id))}


@router.get("/runs.csv")
def export_runs(
    days: int = Query(30, ge=1, le=365),
    project_id: int | None = None,
    db: Session = Depends(get_db),
) -> Response:
    return Response(
        to_csv(_records(db, days, project_id)),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="runs.csv"'},
    )
