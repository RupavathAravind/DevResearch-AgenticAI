from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import CodeChunk, Repository
from app.rag.embeddings import Embedder, get_embedder
from app.services.indexing_core import default_parser
from app.services.ingestion import IngestionStats, ingest


class DatabaseChunkStore:
    def __init__(self, db: Session, repository_id: int):
        self.db = db
        self.repository_id = repository_id

    def existing_hashes(self) -> dict[str, str | None]:
        rows = self.db.execute(
            select(CodeChunk.file_path, func.max(CodeChunk.file_hash))
            .where(CodeChunk.repository_id == self.repository_id)
            .group_by(CodeChunk.file_path)
        )
        return {path: digest for path, digest in rows}

    def delete_files(self, paths: list[str]) -> None:
        for start in range(0, len(paths), 500):
            self.db.execute(
                delete(CodeChunk).where(
                    CodeChunk.repository_id == self.repository_id,
                    CodeChunk.file_path.in_(paths[start : start + 500]),
                )
            )

    def add(self, batch) -> None:
        records = [
            CodeChunk(
                repository_id=self.repository_id,
                file_hash=digest,
                embedding=embedding,
                **vars(chunk),
            )
            for chunk, digest, embedding in batch
        ]
        self.db.add_all(records)
        self.db.flush()

        # Keep memory flat on large repositories.
        for record in records:
            self.db.expunge(record)


class CodeIndexer:
    """
    Builds and incrementally updates the searchable index for a repository.
    """

    def __init__(self, db: Session, embedder: Embedder | None = None):
        self.db = db
        self.embedder = embedder or get_embedder()

    def index_repository(self, repository: Repository) -> IngestionStats:
        if not repository.local_path:
            raise ValueError("Repository does not have a local path.")

        repository_path = Path(repository.local_path)

        if not repository_path.exists():
            raise FileNotFoundError(f"Repository path does not exist: {repository_path}")

        # One transaction: a failure keeps the previous index intact.
        try:
            stats = ingest(
                repository_path,
                DatabaseChunkStore(self.db, repository.id),
                self.embedder,
                default_parser(),
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        return stats
