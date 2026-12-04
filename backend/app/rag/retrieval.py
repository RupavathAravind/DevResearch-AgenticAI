"""Hybrid retrieval: semantic + keyword + structural ranking."""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

SEMANTIC_WEIGHT = 0.5
KEYWORD_WEIGHT = 0.3
STRUCTURAL_WEIGHT = 0.2

STOPWORDS = frozenset(
    "a an and are as at be by do does for from how i in is it of on or "
    "should that the this to what when where which why with".split()
)


@dataclass
class RankedChunk:
    chunk: Any  # anything with file_path, name and content
    score: float


def tokenize(text: str) -> list[str]:
    """Split into lowercase words, breaking snake_case and camelCase apart."""

    tokens: list[str] = []

    for word in re.findall(r"[A-Za-z_][A-Za-z0-9_]*|\d+", text):
        parts = [
            p.lower()
            for p in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", word)
        ]
        tokens += parts

        if len(parts) > 1:
            tokens.append(word.lower())

    return [t for t in tokens if len(t) > 1 and t not in STOPWORDS]


def keyword_scores(query: str, documents: Sequence[str]) -> list[float]:
    """BM25 scores scaled to 0..1 over the candidate set."""

    terms = set(tokenize(query))
    counts = [Counter(tokenize(d)) for d in documents]

    if not terms or not counts:
        return [0.0] * len(documents)

    average = sum(sum(c.values()) for c in counts) / len(counts) or 1.0
    scores = [0.0] * len(counts)

    for term in terms:
        containing = sum(1 for c in counts if term in c)

        if not containing:
            continue

        idf = math.log(1 + (len(counts) - containing + 0.5) / (containing + 0.5))

        for i, count in enumerate(counts):
            frequency = count[term]
            length = sum(count.values())
            scores[i] += idf * (
                frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * length / average))
            )

    best = max(scores)
    return [s / best for s in scores] if best else scores


def structural_score(query: str, file_path: str, name: str | None) -> float:
    """How much the query overlaps the symbol name and file path."""

    terms = set(tokenize(query))

    if not terms:
        return 0.0

    labels = set(tokenize(f"{file_path} {name or ''}"))
    score = len(terms & labels) / len(terms)

    if name and re.search(rf"\b{re.escape(name)}\b", query):
        score = 1.0

    return min(score, 1.0)


def hybrid_rank(
    query: str,
    chunks: Sequence[Any],
    semantic: Sequence[float] | None = None,
    limit: int = 5,
) -> list[RankedChunk]:
    keywords = keyword_scores(
        query, [f"{c.file_path} {c.name or ''}\n{c.content}" for c in chunks]
    )
    ranked = []

    for i, chunk in enumerate(chunks):
        score = KEYWORD_WEIGHT * keywords[i] + STRUCTURAL_WEIGHT * structural_score(
            query, chunk.file_path, chunk.name
        )

        if semantic is not None:
            score += SEMANTIC_WEIGHT * max(semantic[i], 0.0)

        ranked.append(RankedChunk(chunk, score))

    ranked.sort(key=lambda r: (-r.score, r.chunk.file_path, r.chunk.start_line))
    return ranked[:limit]


class InMemoryIndex:
    """Index for the CLI and evaluation runs, which do not need a database."""

    def __init__(self, chunks: Sequence[Any], embedder: Any | None = None):
        self.chunks = list(chunks)
        self.embedder: Any = embedder
        self.vectors = (
            embedder.embed_many([f"{c.file_path}\n{c.content}" for c in self.chunks])
            if embedder and self.chunks
            else None
        )

    def search(self, query: str, limit: int = 8) -> list[RankedChunk]:
        semantic = None

        if self.vectors is not None:
            q = self.embedder.embed(query)
            semantic = [sum(a * b for a, b in zip(q, v, strict=True)) for v in self.vectors]

        return hybrid_rank(query, self.chunks, semantic, limit)
