"""Questions about a codebase, automated reports and codebase statistics."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas.intelligence import (
    AnalyzeRequest,
    AskRequest,
    ReportDetail,
    ReportSummary,
)
from app.database import get_db
from app.llm.client import LLM, HTTPClient, LLMError, Usage
from app.models import AnalysisReport, CodeChunk, Project, Repository
from app.rag.answer import answer_question
from app.services import report_service
from app.services.codebase_report import DEFAULT_QUESTIONS, to_markdown
from app.services.codebase_stats import compute_stats

router = APIRouter(tags=["Codebase intelligence"])


def get_llm() -> LLM:
    try:
        return HTTPClient.from_env()
    except LLMError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


def _indexed_repository(db: Session, project_id: int) -> Repository:
    if db.get(Project, project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")

    repository = db.scalar(select(Repository).where(Repository.project_id == project_id))

    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository not found")

    if not db.scalar(
        select(CodeChunk.id).where(CodeChunk.repository_id == repository.id).limit(1)
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "Index the repository first")

    return repository


@router.post("/projects/{project_id}/ask")
def ask(
    project_id: int,
    data: AskRequest,
    db: Session = Depends(get_db),
    llm: LLM = Depends(get_llm),
) -> dict:
    """Retrieve relevant code and have the model answer, citing files and lines."""

    repository = _indexed_repository(db, project_id)
    sources = report_service.retrieve(db, repository.id, data.question, data.limit)
    usage = Usage()

    try:
        result = answer_question(data.question, sources, llm, usage)
    except LLMError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    return {**result, "usage": {**vars(usage), "estimated_cost": usage.cost()}}


@router.get("/projects/{project_id}/codebase-stats")
def codebase_stats(project_id: int, db: Session = Depends(get_db)) -> dict:
    repository = _indexed_repository(db, project_id)
    return compute_stats(report_service.chunk_info(db, repository.id))


@router.post(
    "/projects/{project_id}/analyze",
    response_model=ReportSummary,
    status_code=status.HTTP_202_ACCEPTED,
)
def analyze(
    project_id: int,
    data: AnalyzeRequest | None = None,
    db: Session = Depends(get_db),
    llm: LLM = Depends(get_llm),
):
    """Start a background codebase report. Poll GET /reports/{id}."""

    repository = _indexed_repository(db, project_id)

    if db.scalar(
        select(AnalysisReport.id).where(
            AnalysisReport.project_id == project_id,
            AnalysisReport.status.in_(report_service.ACTIVE),
        )
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "A report is already being written")

    report = AnalysisReport(
        project_id=project_id,
        commit_sha=repository.commit_sha,
        questions=(data and data.questions) or list(DEFAULT_QUESTIONS),
        status="queued",
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    report_service.executor.submit(report_service.execute, report.id, llm)
    return report


@router.get("/projects/{project_id}/reports", response_model=list[ReportSummary])
def list_reports(project_id: int, db: Session = Depends(get_db)):
    return list(
        db.scalars(
            select(AnalysisReport)
            .where(AnalysisReport.project_id == project_id)
            .order_by(AnalysisReport.id.desc())
            .limit(50)
        )
    )


def _report(db: Session, report_id: int) -> AnalysisReport:
    report = db.get(AnalysisReport, report_id)

    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")

    return report


@router.get("/reports/{report_id}", response_model=ReportDetail)
def get_report(report_id: int, db: Session = Depends(get_db)):
    return _report(db, report_id)


@router.get("/reports/{report_id}/markdown")
def get_report_markdown(report_id: int, db: Session = Depends(get_db)) -> Response:
    report = _report(db, report_id)

    if report.status != "completed":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Report is {report.status}")

    return Response(
        to_markdown(report.result, f"Codebase report {report.id}"),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="report-{report.id}.md"'},
    )
