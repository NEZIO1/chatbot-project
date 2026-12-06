"""`Embedder` for `gemini-embedding-001` on Vertex AI, through the official `google-genai` SDK.

Limits, from Google's documentation (checked on 2026-12-05):

- One text per request. The REST reference says "For `gemini-embedding-001`, each request can only
  include a single input text" (other embedding models take up to 250). So a batch is sent as one
  request per text, in parallel threads, at most `concurrency` at a time, and the results are put
  back in the order of the texts.
  https://docs.cloud.google.com/vertex-ai/generative-ai/docs/embeddings/get-text-embeddings
- Each text is limited to 2048 tokens and is silently truncated beyond that (`autoTruncate`
  defaults to true). A chunk of the ingestion (3200 characters at most, about 1000 tokens in
  Portuguese) is far below it.
- Quotas of the project, read from the Service Usage API: 50,000 input tokens per minute for the
  regional endpoint `us-central1`, and 100,000 requests per minute for the `global` one. A 429 is
  retried like a 5xx; if the quota is the bottleneck, retrying does not make it faster (see
  `scripts/smoke_vertex.py --vazao`, which measures both endpoints).
"""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Self

from google import genai
from google.genai import types

from app.config import Settings
from app.llm._vertex_common import RetryPolicy, new_genai_client
from app.llm.base import LLMResponseError

logger = logging.getLogger(__name__)

# `task_type` tunes the vector for what it will be used for: a stored document and a question
# that searches for it are embedded differently. Mixing them up degrades the search silently.
TASK_DOCUMENT = "RETRIEVAL_DOCUMENT"
TASK_QUERY = "RETRIEVAL_QUERY"


class VertexEmbedder:
    """Embeds with Gemini. Build it with `from_settings`; tests pass a fake SDK client directly.

    Synchronous on purpose: the ingestion is sync, and the agent runs its tools in a thread pool
    (`embed_query` is called from there). Threads, not an event loop, keep it usable from both.
    """

    def __init__(
        self,
        client: genai.Client,
        *,
        model: str,
        dim: int,
        concurrency: int = 8,
        max_attempts: int = 3,
        backoff_s: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        if concurrency <= 0:
            raise ValueError("concurrency must be positive")
        self._client = client
        self._model = model
        self._dim = dim
        self._concurrency = concurrency
        self._retry = RetryPolicy(max_attempts, backoff_s, sleep)

    @classmethod
    def from_settings(cls, settings: Settings, *, timeout_s: float = 60.0) -> Self:
        if settings.gcp_project_id is None:
            raise ValueError("GCP_PROJECT_ID is not set: the real embedding provider is off")
        client = new_genai_client(
            project=settings.gcp_project_id,
            location=settings.embedding_location,
            timeout_s=timeout_s,
        )
        return cls(
            client,
            model=settings.embedding_model,
            dim=settings.embedding_dim,
            concurrency=settings.embedding_concorrencia,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        """One vector per text, in order, for documents that will be stored (RETRIEVAL_DOCUMENT)."""
        if not texts:
            return []
        workers = min(self._concurrency, len(texts))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="embed") as pool:
            futures = [pool.submit(self._embed_one, text, TASK_DOCUMENT) for text in texts]
            try:
                return [future.result() for future in futures]
            except BaseException:
                # One failure fails the batch (the ingestion rolls the gazette back), so do not
                # send the requests that did not start yet.
                for future in futures:
                    future.cancel()
                raise

    def embed_query(self, text: str) -> list[float]:
        """The vector of a user question (RETRIEVAL_QUERY), to search the stored documents."""
        return self._embed_one(text, TASK_QUERY)

    def _embed_one(self, text: str, task_type: str) -> list[float]:
        config = types.EmbedContentConfig(task_type=task_type, output_dimensionality=self._dim)
        response = self._retry.call(
            "embed_content",
            lambda: self._client.models.embed_content(
                model=self._model, contents=text, config=config
            ),
        )
        embeddings = response.embeddings or []
        if len(embeddings) != 1 or not embeddings[0].values:
            raise LLMResponseError(
                f"Embedding response holds {len(embeddings)} vectors for 1 text, expected 1"
            )
        vector = list(embeddings[0].values)
        if len(vector) != self._dim:
            # Another size would fail (or worse, be cut) at the vector(768) column.
            raise LLMResponseError(f"Embedding has {len(vector)} dimensions, expected {self._dim}")
        return vector
