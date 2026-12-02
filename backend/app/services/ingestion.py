"""
Incremental, batched ingestion. No database or ML dependencies.

Each file is fingerprinted. Only new or changed files are chunked and embedded,
so re-indexing a large repository after a small change is cheap.
"""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.services.code_chunker import CodeChunk, CodeChunker
from app.services.code_parser import CodeParser
from app.services.repository_inspector import RepositoryInspector
from app.services.source_reader import SourceReader

logger = logging.getLogger(__name__)

# Bump when chunking changes, so that every file is processed again.
CHUNKER_VERSION = "2"
BATCH_SIZE = 64


class ChunkStore(Protocol):
    def existing_hashes(self) -> dict[str, str | None]: ...

    def delete_files(self, paths: list[str]) -> None: ...

    def add(
        self, batch: list[tuple[CodeChunk, str, list[float]]]
    ) -> None:
        """Save (chunk, file hash, embedding) records."""


@dataclass
class IngestionStats:
    files_discovered: int = 0
    files_indexed: int = 0
    files_unchanged: int = 0
    files_removed: int = 0
    files_skipped: int = 0
    chunks_created: int = 0


def fingerprint(content: str, pipeline_id: str) -> str:
    return hashlib.sha256(f"{pipeline_id}\0{content}".encode()).hexdigest()


def ingest(
    repository_path: Path,
    store: ChunkStore,
    embedder,
    parser: CodeParser | None,
    batch_size: int = BATCH_SIZE,
    progress: Callable[[IngestionStats], None] = lambda stats: None,
) -> IngestionStats:
    files = RepositoryInspector().inspect(repository_path)
    reader = SourceReader()
    chunker = CodeChunker()
    stats = IngestionStats(files_discovered=len(files))

    # A different embedding model or parser must invalidate old chunks.
    model = getattr(embedder, "MODEL_NAME", type(embedder).__name__)
    pipeline_id = f"{CHUNKER_VERSION}:{model}:{parser is not None}"

    existing = store.existing_hashes()
    seen: set[str] = set()
    pending: list[tuple[CodeChunk, str]] = []

    def flush() -> None:
        if not pending:
            return

        vectors = embedder.embed_many([f"{c.file_path}\n{c.content}" for c, _ in pending])
        store.add(
            [(c, digest, v) for (c, digest), v in zip(pending, vectors, strict=True)]
        )
        stats.chunks_created += len(pending)
        pending.clear()
        progress(stats)

    for file_info in files:
        if not file_info.indexable:
            continue

        try:
            content = reader.read(repository_path, file_info.path).content
            digest = fingerprint(content, pipeline_id)

            if existing.get(file_info.path) == digest:
                seen.add(file_info.path)
                stats.files_unchanged += 1
                continue

            chunks = chunker.chunk_file(file_info, content, parser)
        except (OSError, ValueError, RecursionError) as exc:
            # One unreadable file must not abort the whole index.
            logger.warning("Skipping %s: %s", file_info.path, exc)
            stats.files_skipped += 1
            continue

        if not chunks:
            stats.files_skipped += 1
            continue

        seen.add(file_info.path)

        if file_info.path in existing:
            store.delete_files([file_info.path])

        for chunk in chunks:
            # PostgreSQL text columns reject NUL bytes.
            chunk.content = chunk.content.replace("\x00", "")
            pending.append((chunk, digest))

            if len(pending) >= batch_size:
                flush()

        stats.files_indexed += 1

    flush()
    removed = sorted(set(existing) - seen)

    if removed:
        store.delete_files(removed)
        stats.files_removed = len(removed)

    return stats
