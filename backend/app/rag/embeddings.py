"""Embedding providers. Both produce normalised 384-dimension vectors."""

import hashlib
import math
import os
from functools import lru_cache
from typing import Protocol

from app.rag.retrieval import tokenize

DIMENSION = 384


class Embedder(Protocol):
    def embed(self, text: str) -> list[float]: ...

    def embed_many(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    """
    Dependency-free bag-of-words embedding.

    Much weaker than a neural model. Meant for tests, CI and machines where
    installing PyTorch is not practical.
    """

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * DIMENSION

        for token in tokenize(text):
            digest = hashlib.sha256(token.encode()).digest()
            index = int.from_bytes(digest[:4], "big") % DIMENSION
            vector[index] += 1.0 if digest[4] % 2 else -1.0

        norm = math.sqrt(sum(v * v for v in vector))

        if norm == 0:
            vector[0] = 1.0
            return vector

        return [v / norm for v in vector]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]


@lru_cache
def get_embedder() -> Embedder:
    """Return the configured embedder, loading the model only once."""

    if os.getenv("EMBEDDING_PROVIDER", "local") == "hash":
        return HashingEmbedder()

    from app.services.embedding_service import EmbeddingService

    return EmbeddingService()
