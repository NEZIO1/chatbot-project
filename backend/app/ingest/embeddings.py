"""Embedding interface used by the ingestion, plus a deterministic fake for tests and local runs."""

import hashlib
import math
import random
from typing import Protocol


class Embedder(Protocol):
    """Turns texts into vectors. The real implementation (a provider adapter) comes with task A1."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector per text, in the same order."""
        ...


class FakeEmbedder:
    """Deterministic pseudo-embeddings: the same text always gives the same unit vector.

    The vectors carry no meaning (similar texts are not close), so semantic search over data
    ingested with this class is noise. It exists to exercise the pipeline and the database
    without calling any paid service.
    """

    def __init__(self, dim: int) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        # Seeding with a SHA-256 digest (not hash()) keeps the result stable across processes.
        rng = random.Random(hashlib.sha256(text.encode("utf-8")).digest())
        vector = [rng.gauss(0.0, 1.0) for _ in range(self.dim)]
        norm = math.sqrt(sum(x * x for x in vector))
        # Unit length, like most real embedding models, so cosine distance behaves normally.
        return [x / norm for x in vector]
