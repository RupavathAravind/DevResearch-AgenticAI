from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import CodeChunk, Repository
from app.services.code_chunker import CodeChunker
from app.services.code_parser import CodeParser
from app.services.embedding_service import EmbeddingService
from app.services.repository_inspector import RepositoryInspector
from app.services.source_reader import SourceReader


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

    def __init__(
        self,
        db: Session,
    ):
        self.db = db
        self.inspector = RepositoryInspector()
        self.reader = SourceReader()
        self.parser = CodeParser()
        self.chunker = CodeChunker()
        self.embedding_service = EmbeddingService()

    def index_repository(
        self,
        repository: Repository,
    ) -> IndexingResult:
        if not repository.local_path:
            raise ValueError(
                "Repository does not have a local path."
            )

        repository_path = Path(
            repository.local_path
        )

        if not repository_path.exists():
            raise FileNotFoundError(
                f"Repository path does not exist: "
                f"{repository_path}"
            )

        files = self.inspector.inspect(
            repository_path
        )

        indexable_files = [
            file
            for file in files
            if file.indexable
        ]

        self._delete_existing_chunks(
            repository.id
        )

        chunks_created = 0
        files_indexed = 0
        files_skipped = 0

        for file_info in indexable_files:
            try:
                source = self.reader.read(
                    repository_path,
                    file_info.path,
                )

                nodes = self.parser.parse(
                    source.content,
                    file_info.language,
                )

                if not nodes:
                    files_skipped += 1
                    continue

                chunks = self.chunker.create_chunks(
                    file_info,
                    nodes,
                )

                if not chunks:
                    files_skipped += 1
                    continue

                contents = [
                    chunk.content
                    for chunk in chunks
                ]

                embeddings = (
                    self.embedding_service.embed_many(
                        contents
                    )
                )

                for chunk, embedding in zip(
                    chunks,
                    embeddings,
                ):
                    record = CodeChunk(
                        repository_id=repository.id,
                        file_path=chunk.file_path,
                        language=chunk.language,
                        file_type=chunk.file_type,
                        node_type=chunk.node_type,
                        name=chunk.name,
                        start_line=chunk.start_line,
                        end_line=chunk.end_line,
                        content=chunk.content,
                        embedding=embedding,
                    )

                    self.db.add(record)

                    chunks_created += 1

                files_indexed += 1

            except ValueError as exc:
                if "Unsupported language" in str(exc):
                    print(
                        f"Skipping unsupported language: "
                        f"{file_info.path} "
                        f"({file_info.language})"
                    )

                    files_skipped += 1
                    continue

                raise

        self.db.commit()

        return IndexingResult(
            repository_id=repository.id,
            files_discovered=len(files),
            files_indexed=files_indexed,
            files_skipped=files_skipped,
            chunks_created=chunks_created,
        )

    def _delete_existing_chunks(
        self,
        repository_id: int,
    ) -> None:
        self.db.execute(
            delete(CodeChunk).where(
                CodeChunk.repository_id
                == repository_id
            )
        )