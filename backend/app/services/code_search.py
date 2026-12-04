from dataclasses import dataclass

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.models import CodeChunk
from app.rag.embeddings import Embedder, get_embedder
from app.rag.retrieval import hybrid_rank, tokenize


@dataclass
class SearchResult:
    chunk: CodeChunk
    score: float


def _pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class CodeSearchService:
    """
    Hybrid search over indexed code chunks.

    Vector and keyword queries each nominate candidates, which are then
    re-ranked with semantic, keyword and structural scores.
    """

    CANDIDATES = 50

    def __init__(self, db: Session, embedder: Embedder | None = None):
        self.db = db
        self.embedder = embedder or get_embedder()

    def search(
        self,
        repository_id: int,
        query: str,
        limit: int = 5,
    ) -> list[SearchResult]:
        if not query.strip():
            raise ValueError("Search query cannot be empty.")

        if limit < 1:
            raise ValueError("Search limit must be greater than zero.")

        # The HNSW index is shared by all repositories, so keep scanning until
        # enough rows survive the repository filter. Applies to this transaction.
        self.db.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        self.db.execute(text("SET LOCAL hnsw.ef_search = 100"))

        distance = CodeChunk.embedding.cosine_distance(self.embedder.embed(query))
        base = select(CodeChunk, distance.label("distance")).where(
            CodeChunk.repository_id == repository_id,
            CodeChunk.embedding.is_not(None),
        )

        rows = list(self.db.execute(base.order_by(distance).limit(self.CANDIDATES)))

        # Longest terms first: they are usually the most specific.
        terms = sorted(set(tokenize(query)), key=lambda t: (-len(t), t))[:8]

        if terms:
            # ILIKE on the raw column can use the trigram index. Adding 0 to the
            # distance ranks these matches exactly instead of via the HNSW index.
            matches = or_(
                *[CodeChunk.content.ilike(_pattern(t), escape="\\") for t in terms]
            )
            rows += self.db.execute(
                base.where(matches).order_by(distance + 0).limit(self.CANDIDATES)
            )

        candidates = {chunk.id: (chunk, 1.0 - float(d)) for chunk, d in rows}
        chunks = [c for c, _ in candidates.values()]
        semantic = [s for _, s in candidates.values()]

        return [
            SearchResult(chunk=r.chunk, score=r.score)
            for r in hybrid_rank(query, chunks, semantic, limit)
        ]
