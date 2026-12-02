from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TaskCreate(BaseModel):
    project_id: int
    title: str | None = Field(default=None, max_length=255)
    description: str = Field(default="", max_length=20_000)
    issue_number: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def title_or_issue(self):
        if not (self.title and self.title.strip()) and self.issue_number is None:
            raise ValueError("Provide a title or a GitHub issue_number.")
        return self


class TaskResponse(BaseModel):
    id: int
    project_id: int
    title: str
    description: str
    status: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RunResponse(BaseModel):
    id: int
    task_id: int
    status: str
    started_at: datetime
    completed_at: datetime | None
    iterations: int
    branch: str | None
    error: str | None
    pr_url: str | None

    model_config = ConfigDict(from_attributes=True)


class EventResponse(BaseModel):
    id: int
    agent: str
    event_type: str
    message: str
    data: dict
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)
