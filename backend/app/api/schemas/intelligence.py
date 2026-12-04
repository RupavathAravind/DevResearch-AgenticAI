from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class AskRequest(BaseModel):
    question: Question
    limit: int = Field(default=8, ge=1, le=20)


class AnalyzeRequest(BaseModel):
    # Leave out to use the standard questions.
    questions: list[Question] | None = Field(default=None, min_length=1, max_length=8)


class ReportSummary(BaseModel):
    id: int
    project_id: int
    status: str
    commit_sha: str | None
    error: str | None
    created_at: datetime
    completed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class ReportDetail(ReportSummary):
    questions: list[str]
    result: dict | None
