"""Turns a repository folder into chunks. No database or ML dependencies."""

import logging
from dataclasses import dataclass
from pathlib import Path

from app.services.code_chunker import CodeChunk, CodeChunker
from app.services.code_parser import CodeParser
from app.services.repository_inspector import RepositoryInspector
from app.services.source_reader import SourceReader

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


def collect_chunks(
    repository_path: Path,
    parser: CodeParser | None = None,
) -> CollectedChunks:
    files = RepositoryInspector().inspect(repository_path)
    reader = SourceReader()
    chunker = CodeChunker()
    parser = parser or default_parser()

    chunks: list[CodeChunk] = []
    indexed = skipped = 0

    for file_info in files:
        if not file_info.indexable:
            continue

        try:
            source = reader.read(repository_path, file_info.path)
            file_chunks = chunker.chunk_file(file_info, source.content, parser)
        except (OSError, ValueError, RecursionError) as exc:
            # One unreadable file must not abort the whole index.
            logger.warning("Skipping %s: %s", file_info.path, exc)
            skipped += 1
            continue

        if not file_chunks:
            skipped += 1
            continue

        # PostgreSQL text columns reject NUL bytes.
        for chunk in file_chunks:
            chunk.content = chunk.content.replace("\x00", "")

        chunks += file_chunks
        indexed += 1

    return CollectedChunks(chunks, len(files), indexed, skipped)
