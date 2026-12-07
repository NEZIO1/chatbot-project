"""`Embedder` for `gemini-embedding-001`, through the official `google-genai` SDK.

It works on Vertex AI (Application Default Credentials) and on the Gemini Developer API (an API
key); `Settings.gemini_api_key` picks the second, and the adapter tells the two apart by
`client.vertexai`. Both serve the same model and take the same task types and dimension. The
differences are in `_request` (which REST method) and in what the response reports: only Vertex
answers per-text token statistics (see `_embed_one`).

Limits, from Google's documentation (checked on 2026-12-05):

- One text per request. The REST reference says "For `gemini-embedding-001`, each request can only
  include a single input text" (other embedding models take up to 250). So a batch is sent as one
  request per text, in parallel threads, at most `concurrency` at a time, and the results are put
  back in the order of the texts.
  https://docs.cloud.google.com/vertex-ai/generative-ai/docs/embeddings/get-text-embeddings
- Each text is limited to 2048 tokens and is silently truncated beyond that (`autoTruncate`
  defaults to true). A chunk of the ingestion has 2000 characters at most, which stays under it
  even for tables of numbers (measured at 1.1 characters per token).
- Quotas of the project, read from the Service Usage API: 50,000 input tokens per minute for the
  regional endpoint `us-central1`. The `global` endpoint answers 404 for this model on this
  project (measured on 2026-12-05 with `scripts/smoke_vertex.py --vazao`).
- Gazette text is dense: the API reported 1.5 to 3 characters per token on real excerpts (tables,
  numbers, CNPJs), and up to 2,889 tokens for 3,180 characters of a table. At 50,000 tokens per
  minute a few dozen chunks per minute fit, far below what 8 parallel requests can send. So the
  requests are paced by `TokenPacer` instead of being fired and retried on 429.

The quota above belongs to Vertex. The Gemini Developer API has its own (per project and billing
tier, shown in AI Studio), which is usually far larger: raise `embedding_tokens_por_minuto` once
it is known, because the pacer is what limits the ingestion there.
"""

import logging
import math
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol, Self

from google import genai
from google.genai import types

from app.config import Settings
from app.llm._vertex_common import RetryPolicy, genai_client_from_settings
from app.llm.base import LLMResponseError

logger = logging.getLogger(__name__)

# `task_type` tunes the vector for what it will be used for: a stored document and a question
# that searches for it are embedded differently. Mixing them up degrades the search silently.
TASK_DOCUMENT = "RETRIEVAL_DOCUMENT"
TASK_QUERY = "RETRIEVAL_QUERY"

# Characters per token assumed before the API reports the real count (measured: 1.5 to 3).
_CHARS_PER_TOKEN = 2.5


def estimate_tokens(text: str) -> int:
    """A guess of the tokens of `text`, corrected afterwards by `TokenPacer.settle`."""
    return max(1, math.ceil(len(text) / _CHARS_PER_TOKEN))


class Pacer(Protocol):
    def reserve(self, tokens: int) -> None: ...

    def settle(self, estimated: int, actual: int) -> None: ...


class TokenPacer:
    """Spreads requests over time so the tokens sent never pass a per-minute quota.

    This is rate limiting on the client side, as a schedule: each request books the next slot,
    which starts when the tokens of the previous ones have "drained" at the quota's rate. A quota
    counted per minute is not helped by quick retries, so it is better never to hit it.
    `reserve` books with an estimate before the request; `settle` moves the schedule by the
    difference once the API reports the real count. Thread-safe: the embedder calls it from its
    worker threads. `clock` and `sleep` are injectable so tests do not wait.
    """

    def __init__(
        self,
        tokens_per_minute: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if tokens_per_minute <= 0:
            raise ValueError("tokens_per_minute must be positive")
        self._per_second = tokens_per_minute / 60.0
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_free = clock()

    def reserve(self, tokens: int) -> None:
        with self._lock:
            now = self._clock()
            start = max(now, self._next_free)
            self._next_free = start + tokens / self._per_second
        # Sleep outside the lock, so other threads can book the following slots meanwhile.
        if start > now:
            self._sleep(start - now)

    def settle(self, estimated: int, actual: int) -> None:
        with self._lock:
            self._next_free += (actual - estimated) / self._per_second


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
        pacer: Pacer | None = None,
        max_attempts: int = 6,
        backoff_s: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """`max_attempts` and `backoff_s` give waits of 2, 4, 8, 16 and 32 s: about one minute,
        the window of the quota. Without a `pacer` the requests are not paced (tests)."""
        if dim <= 0:
            raise ValueError("dim must be positive")
        if concurrency <= 0:
            raise ValueError("concurrency must be positive")
        self._client = client
        self._model = model
        self._dim = dim
        self._concurrency = concurrency
        self._pacer = pacer
        self._retry = RetryPolicy(max_attempts, backoff_s, sleep)

    @classmethod
    def from_settings(cls, settings: Settings, *, timeout_s: float = 60.0) -> Self:
        client = genai_client_from_settings(
            settings, location=settings.embedding_location, timeout_s=timeout_s
        )
        return cls(
            client,
            model=settings.embedding_model,
            dim=settings.embedding_dim,
            concurrency=settings.embedding_concorrencia,
            pacer=TokenPacer(settings.embedding_tokens_por_minuto),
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
        estimated = estimate_tokens(text)
        if self._pacer is not None:
            self._pacer.reserve(estimated)
        response = self._retry.call("embed_content", lambda: self._request(text, config))
        embeddings = response.embeddings or []
        if len(embeddings) != 1 or not embeddings[0].values:
            raise LLMResponseError(
                f"Embedding response holds {len(embeddings)} vectors for 1 text, expected 1"
            )
        # Only Vertex reports the tokens of each text. The Gemini Developer API answers neither
        # `statistics` nor `usage_metadata` (measured on 2026-12-06), so there the pacer keeps its
        # estimate. A text cut at 2048 tokens is not detected in either mode: Vertex has
        # `statistics.truncated`, which is not read, and the Gemini Developer API answered a
        # 12,000-character text (about three times the limit) with no flag at all. The ingestion
        # keeps chunks under 2,000 characters, which is what prevents the cut.
        actual = embeddings[0].statistics.token_count if embeddings[0].statistics else None
        if self._pacer is not None and actual is not None:
            self._pacer.settle(estimated, int(actual))
        vector = list(embeddings[0].values)
        if len(vector) != self._dim:
            # Another size would fail (or worse, be cut) at the vector(768) column.
            raise LLMResponseError(f"Embedding has {len(vector)} dimensions, expected {self._dim}")
        return vector

    def _request(self, text: str, config: types.EmbedContentConfig) -> types.EmbedContentResponse:
        if not self._client.vertexai:
            # The Gemini Developer API: the public call, which sends `batchEmbedContents`. It
            # takes a list of texts, but one per request keeps the pacing, the retry and the
            # failure of one text apart from the rest, exactly as on Vertex.
            return self._client.models.embed_content(
                model=self._model, contents=text, config=config
            )
        # The `predict` REST method, not `embedContent`. On this project `embedContent` answers
        # 403 PERMISSION_DENIED ("Access requires an eligible paid billing account") for
        # gemini-embedding-001, intermittently, while `predict` serves the same model and
        # vectors. The public `embed_content` always picks `embedContent` for a "gemini" model
        # (google-genai 3.7.0, `_transformers.t_is_vertex_embed_content_model`), so this calls
        # the SDK's private entry point that takes the method. The SDK version is pinned in
        # uv.lock and `scripts/smoke_vertex.py` exercises this call. Measured on 2026-12-06:
        # embedContent answered 403 while every predict call (over 150, two whole gazettes
        # included) answered 200.
        return self._client.models._embed_content(
            model=self._model,
            contents=text,
            embedding_api_type=types.EmbeddingApiType.PREDICT,
            config=config,
        )
