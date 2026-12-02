from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RepositoryCreate(BaseModel):
    github_url: str
    default_branch: str | None = None


class RepositoryResponse(BaseModel):
    id: int
    project_id: int
    github_url: str
    default_branch: str
    local_path: str | None
    commit_sha: str | None
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)