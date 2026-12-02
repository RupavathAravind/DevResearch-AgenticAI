"""Turns a repository folder into chunks in memory (CLI and evaluation)."""

import logging
from dataclasses import dataclass
from pathlib import Path

from app.services.code_chunker import CodeChunk
from app.services.code_parser import CodeParser
from app.services.ingestion import ingest

logger = logging.getLogger(__name__)


@dataclass
class CollectedChunks:
    chunks: list[CodeChunk]
    files_discovered: int
    files_indexed: int
    files_skipped: int


def default_parser() -> CodeParser | None:
    try:
        return CodeParser()
    except ImportError:
        logger.warning(
            "tree-sitter is not installed; Python files will be chunked by lines."
        )
        return None


class _ListStore:
    def __init__(self):
        self.chunks: list[CodeChunk] = []

    def existing_hashes(self) -> dict[str, str | None]:
        return {}

    def delete_files(self, paths: list[str]) -> None:
        pass

    def add(self, batch) -> None:
        self.chunks += [chunk for chunk, _, _ in batch]


class _NoEmbedder:
    def embed_many(self, texts: list[str]) -> list[list[float]]:
        return [[] for _ in texts]


def collect_chunks(
    repository_path: Path,
    parser: CodeParser | None = None,
) -> CollectedChunks:
    store = _ListStore()
    stats = ingest(repository_path, store, _NoEmbedder(), parser or default_parser())
    return CollectedChunks(
        store.chunks, stats.files_discovered, stats.files_indexed, stats.files_skipped
    )
