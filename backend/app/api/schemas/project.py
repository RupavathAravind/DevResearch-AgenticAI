from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.tools.git import GitError, parse_github_url


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    github_url: str
    default_branch: str = Field(default="main", max_length=255)
    language: str | None = Field(default=None, max_length=100)

    @field_validator("github_url")
    @classmethod
    def github_only(cls, value: str) -> str:
        try:
            parse_github_url(value)
        except GitError as exc:
            raise ValueError(str(exc)) from exc
        return value


class ProjectResponse(BaseModel):
    id: int
    name: str
    github_url: str
    default_branch: str
    language: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)