from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Project, Repository
from app.api.schemas.search import (
    CodeSearchRequest,
    CodeSearchResponse,
    CodeSearchResult,
)
from app.services.code_search import CodeSearchService


router = APIRouter(
    prefix="/projects",
    tags=["search"],
)


@router.post(
    "/{project_id}/search",
    response_model=CodeSearchResponse,
)
def search_code(
    project_id: int,
    search_data: CodeSearchRequest,
    db: Session = Depends(get_db),
) -> CodeSearchResponse:

    # 1. Check project exists
    project = db.get(Project, project_id)

    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    # 2. Find repository
    repository = (
        db.query(Repository)
        .filter(
            Repository.project_id == project_id
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found",
        )

    # 3. Make sure repository has been indexed
    from app.models import CodeChunk

    chunk_exists = (
        db.query(CodeChunk.id)
        .filter(
            CodeChunk.repository_id
            == repository.id
        )
        .first()
    )

    if chunk_exists is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Repository has not been indexed",
        )

    # 4. Perform semantic search
    search_service = CodeSearchService(db)

    results = search_service.search(
        repository_id=repository.id,
        query=search_data.query,
        limit=search_data.limit,
    )

    # 5. Convert database results to API response
    response_results = [
        CodeSearchResult(
            file_path=result.chunk.file_path,
            language=result.chunk.language,
            node_type=result.chunk.node_type,
            name=result.chunk.name,
            start_line=result.chunk.start_line,
            end_line=result.chunk.end_line,
            score=result.score,
            content=result.chunk.content,
        )
        for result in results
    ]

    return CodeSearchResponse(
        project_id=project_id,
        query=search_data.query,
        results=response_results,
    )