from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ProjectCreate(BaseModel):
    name: str
    github_url: str
    default_branch: str = "main"
    language: str | None = None


class ProjectResponse(BaseModel):
    id: int
    name: str
    github_url: str
    default_branch: str
    language: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)