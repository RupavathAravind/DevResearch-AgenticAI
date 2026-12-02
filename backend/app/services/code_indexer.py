from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import CodeChunk, Repository
from app.rag.embeddings import Embedder, get_embedder
from app.services.indexing_core import collect_chunks


@dataclass
class IndexingResult:
    repository_id: int
    files_discovered: int
    files_indexed: int
    files_skipped: int
    chunks_created: int


class CodeIndexer:
    """
    Builds a searchable code index for a repository.
    """

    BATCH_SIZE = 64

    def __init__(self, db: Session, embedder: Embedder | None = None):
        self.db = db
        self.embedder = embedder or get_embedder()

    def index_repository(self, repository: Repository) -> IndexingResult:
        if not repository.local_path:
            raise ValueError("Repository does not have a local path.")

        repository_path = Path(repository.local_path)

        if not repository_path.exists():
            raise FileNotFoundError(
                f"Repository path does not exist: {repository_path}"
            )

        collected = collect_chunks(repository_path)

        # Delete and insert in one transaction so a failure keeps the old index.
        try:
            self.db.execute(
                delete(CodeChunk).where(CodeChunk.repository_id == repository.id)
            )

            for start in range(0, len(collected.chunks), self.BATCH_SIZE):
                batch = collected.chunks[start : start + self.BATCH_SIZE]
                embeddings = self.embedder.embed_many(
                    [f"{c.file_path}\n{c.content}" for c in batch]
                )

                for chunk, embedding in zip(batch, embeddings, strict=True):
                    self.db.add(
                        CodeChunk(
                            repository_id=repository.id,
                            embedding=embedding,
                            **vars(chunk),
                        )
                    )

            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        return IndexingResult(
            repository_id=repository.id,
            files_discovered=collected.files_discovered,
            files_indexed=collected.files_indexed,
            files_skipped=collected.files_skipped,
            chunks_created=len(collected.chunks),
        )
