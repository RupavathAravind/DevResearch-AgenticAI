from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CodeChunk
from app.services.embedding_service import EmbeddingService


@dataclass
class SearchResult:
    chunk: CodeChunk
    score: float


class CodeSearchService:
    """
    Performs semantic search over indexed code chunks.
    """

    def __init__(self, db: Session):
        self.db = db
        self.embedding_service = EmbeddingService()

    def search(
        self,
        repository_id: int,
        query: str,
        limit: int = 5,
    ) -> list[SearchResult]:
        if not query.strip():
            raise ValueError(
                "Search query cannot be empty."
            )

        if limit < 1:
            raise ValueError(
                "Search limit must be greater than zero."
            )

        query_embedding = self.embedding_service.embed(
            query
        )

        distance = CodeChunk.embedding.cosine_distance(
            query_embedding
        )

        statement = (
            select(
                CodeChunk,
                distance.label("distance"),
            )
            .where(
                CodeChunk.repository_id == repository_id,
                CodeChunk.embedding.is_not(None),
            )
            .order_by(distance)
            .limit(limit)
        )

        rows = self.db.execute(statement).all()

        return [
            SearchResult(
                chunk=chunk,
                score=1.0 - float(distance_value),
            )
            for chunk, distance_value in rows
        ]