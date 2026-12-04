"""Database side of questions and reports: retrieval, statistics and the background job."""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.llm.client import LLM, HTTPClient
from app.models import AnalysisReport, CodeChunk, Repository
from app.rag.answer import Source
from app.services.code_search import CodeSearchService
from app.services.codebase_report import build_report
from app.services.codebase_stats import ChunkInfo, compute_stats

logger = logging.getLogger(__name__)

ACTIVE = ("queued", "running")

executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="analysis")


def retrieve(db: Session, repository_id: int, question: str, limit: int = 8) -> list[Source]:
    results = CodeSearchService(db).search(repository_id, question, limit)
    sources = [Source.from_chunk(r.chunk) for r in results]
    db.commit()  # do not hold a transaction open while the model is thinking
    return sources


def chunk_info(db: Session, repository_id: int) -> list[ChunkInfo]:
    """Metadata only: chunk text and vectors are not loaded."""

    rows = db.execute(
        select(
            CodeChunk.file_path,
            CodeChunk.language,
            CodeChunk.node_type,
            CodeChunk.name,
            CodeChunk.start_line,
            CodeChunk.end_line,
        ).where(CodeChunk.repository_id == repository_id)
    )
    return [ChunkInfo(*row) for row in rows]


def recover_interrupted(db: Session) -> None:
    db.execute(
        update(AnalysisReport)
        .where(AnalysisReport.status.in_(ACTIVE))
        .values(status="failed", error="Interrupted by a server restart.")
    )
    db.commit()


def execute(report_id: int, llm: LLM | None = None) -> None:
    """Background job for one report."""

    with SessionLocal() as db:
        report = db.get(AnalysisReport, report_id)

        if report is None or report.status != "queued":
            return

        report.status = "running"
        db.commit()

        try:
            repository = db.scalar(
                select(Repository).where(Repository.project_id == report.project_id)
            )
            repository_id = repository.id
            chunks = chunk_info(db, repository_id)
            result = build_report(
                report.questions,
                lambda question: retrieve(db, repository_id, question),
                llm or HTTPClient.from_env(),
                compute_stats(chunks),
                list({c.file_path for c in chunks}),
            )
            report = db.get(AnalysisReport, report_id)
            report.result = result
            report.status = "completed"
        except Exception as exc:
            logger.exception("Analysis report %s failed", report_id)
            db.rollback()
            report = db.get(AnalysisReport, report_id)
            report.status = "failed"
            report.error = f"{type(exc).__name__}: {exc}".replace("\x00", "")[:2000]

        report.completed_at = datetime.now(UTC)
        db.commit()
