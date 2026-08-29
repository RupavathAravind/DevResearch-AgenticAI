from pydantic import BaseModel, Field


class CodeSearchRequest(BaseModel):
    query: str = Field(
        min_length=1,
        max_length=1000,
    )

    limit: int = Field(
        default=5,
        ge=1,
        le=20,
    )


class CodeSearchResult(BaseModel):
    file_path: str
    language: str
    node_type: str
    name: str | None
    start_line: int
    end_line: int
    score: float
    content: str


class CodeSearchResponse(BaseModel):
    project_id: int
    query: str
    results: list[CodeSearchResult]