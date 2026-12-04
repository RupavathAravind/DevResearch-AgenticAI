"""Statistics about an indexed codebase. Pure functions, no database."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

TOP = 10


@dataclass
class ChunkInfo:
    file_path: str
    language: str
    node_type: str
    name: str | None
    start_line: int
    end_line: int


def _module(path: str) -> str:
    """Up to two leading folders, e.g. backend/app."""

    folders = path.replace("\\", "/").split("/")[:-1]
    return "/".join(folders[:2]) or "(root)"


def _grouped(files: dict[str, tuple[str, int]], key) -> list[dict]:
    totals: dict[str, list[int]] = {}

    for path, (language, lines) in files.items():
        entry = totals.setdefault(key(path, language), [0, 0])
        entry[0] += 1
        entry[1] += lines

    return [
        {"name": name, "files": count, "lines": lines}
        for name, (count, lines) in sorted(totals.items(), key=lambda i: (-i[1][1], i[0]))
    ]


def compute_stats(chunks: Iterable[ChunkInfo]) -> dict:
    chunks = list(chunks)
    # A file's length is the last line any of its chunks reaches.
    files: dict[str, tuple[str, int]] = {}

    for chunk in chunks:
        previous = files.get(chunk.file_path, (chunk.language, 0))[1]
        files[chunk.file_path] = (chunk.language, max(previous, chunk.end_line))

    symbols = [c for c in chunks if c.node_type in {"function", "class"}]
    largest = sorted(symbols, key=lambda c: (c.start_line - c.end_line, c.file_path, c.start_line))

    return {
        "files": len(files),
        "chunks": len(chunks),
        "lines": sum(lines for _, lines in files.values()),
        "languages": _grouped(files, lambda path, language: language),
        "modules": _grouped(files, lambda path, language: _module(path)),
        "symbols": dict(Counter(c.node_type for c in symbols)),
        "largest_symbols": [
            {
                "name": c.name,
                "type": c.node_type,
                "file_path": c.file_path,
                "start_line": c.start_line,
                "lines": c.end_line - c.start_line + 1,
            }
            for c in largest[:TOP]
        ],
        "largest_files": [
            {"file_path": path, "lines": lines}
            for path, (_, lines) in sorted(files.items(), key=lambda i: (-i[1][1], i[0]))[:TOP]
        ],
    }
