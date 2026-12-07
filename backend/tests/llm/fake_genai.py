"""A stand-in for `google.genai.Client`, so the Vertex adapters are tested without any network.

It exposes only what the adapters use: `client.vertexai`, `client.models.generate_content`,
`client.models.embed_content` and `client.aio.models.generate_content_stream`. Responses are
real `google.genai.types` objects, so the tests also check that the adapters read the SDK's
actual field names.

`generate_content` and the stream consume a script: a list with one item per call. An item is either
the response (or, for the stream, the list of chunks) or an exception to raise. A chunk list may
hold an exception too, raised when the stream reaches it. Every call is recorded.
"""

from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from google.genai import errors, types


@dataclass
class Call:
    model: str
    contents: Any
    config: Any


def api_error(code: int, status: str = "ERROR") -> errors.APIError:
    """An error shaped like the SDK's own, with a message that must never reach our messages."""
    payload = {"error": {"code": code, "status": status, "message": "SECRET-PROMPT-ECHO"}}
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, payload)


def text_part(text: str, *, signature: bytes | None = None, thought: bool | None = None):
    return types.Part(text=text, thought_signature=signature, thought=thought)


def call_part(
    name: str,
    args: dict[str, Any],
    *,
    id: str | None = None,
    signature: bytes | None = None,
) -> types.Part:
    return types.Part(
        function_call=types.FunctionCall(id=id, name=name, args=args), thought_signature=signature
    )


def usage(prompt: int | None, candidates: int | None, thoughts: int | None = None):
    return types.GenerateContentResponseUsageMetadata(
        prompt_token_count=prompt,
        candidates_token_count=candidates,
        thoughts_token_count=thoughts,
    )


def response(
    *parts: types.Part,
    finish: types.FinishReason | None = types.FinishReason.STOP,
    usage_metadata: types.GenerateContentResponseUsageMetadata | None = None,
) -> types.GenerateContentResponse:
    """One response (or stream chunk) with a single candidate holding `parts`."""
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(role="model", parts=list(parts)), finish_reason=finish
            )
        ],
        usage_metadata=usage_metadata,
    )


class FakeModels:
    """The sync `client.models`: `generate_content` is scripted and `embed_content` is a function.

    `embed` receives (text, config) and returns an `EmbedContentResponse` or raises. A function
    (not a script) because the embedder calls it from several threads, in no fixed order.
    """

    def __init__(self, generate: list[Any], embed: Callable[[str, Any], Any] | None) -> None:
        self._script = deque(generate)
        self._embed = embed
        self.calls: list[Call] = []
        self.embed_calls: list[Call] = []
        self.embed_api_types: list[Any] = []

    def generate_content(self, *, model: str, contents: Any, config: Any = None):
        self.calls.append(Call(model, contents, config))
        if not self._script:
            raise AssertionError(f"unexpected call #{len(self.calls)}: the script is exhausted")
        item = self._script.popleft()
        if isinstance(item, Exception):
            raise item
        return item

    def embed_content(self, *, model: str, contents: Any, config: Any = None):
        self.embed_calls.append(Call(model, contents, config))
        assert self._embed is not None, "this test did not expect an embed_content call"
        return self._embed(contents, config)

    def _embed_content(
        self, *, model: str, contents: Any, embedding_api_type: Any = None, config: Any = None
    ):
        """The SDK's private entry point, which lets the caller pick the REST method."""
        self.embed_api_types.append(embedding_api_type)
        return self.embed_content(model=model, contents=contents, config=config)


class FakeAioModels:
    def __init__(self, script: list[Any]) -> None:
        self._script = deque(script)
        self.calls: list[Call] = []
        self.closed_streams = 0  # streams whose generator finished or was closed early

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None
    ) -> AsyncIterator[types.GenerateContentResponse]:
        # Like the SDK: awaiting this call opens the request (errors of the opening raise here),
        # and iterating the result reads the chunks.
        self.calls.append(Call(model, contents, config))
        if not self._script:
            raise AssertionError(f"unexpected call #{len(self.calls)}: the script is exhausted")
        item = self._script.popleft()
        if isinstance(item, Exception):
            raise item
        return self._chunks(item)

    async def _chunks(self, items: list[Any]) -> AsyncIterator[types.GenerateContentResponse]:
        try:
            for item in items:
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            self.closed_streams += 1


class _Aio:
    def __init__(self, models: FakeAioModels) -> None:
        self.models = models


class FakeGenaiClient:
    """`vertexai=False` stands for a client built with an API key (Gemini Developer API)."""

    def __init__(
        self,
        *,
        generate: list[Any] = (),
        stream: list[Any] = (),
        embed: Callable[[str, Any], Any] | None = None,
        vertexai: bool = True,
    ) -> None:
        self.vertexai = vertexai
        self.models = FakeModels(list(generate), embed)
        self.aio = _Aio(FakeAioModels(list(stream)))

    @property
    def generate_calls(self) -> list[Call]:
        return self.models.calls

    @property
    def stream_calls(self) -> list[Call]:
        return self.aio.models.calls

    @property
    def embed_calls(self) -> list[Call]:
        return self.models.embed_calls


def embedding_response(
    *vectors: list[float], token_count: int | None = None
) -> types.EmbedContentResponse:
    """`token_count` mimics Vertex's per-text statistics; None leaves them out."""
    statistics = None
    if token_count is not None:
        statistics = types.ContentEmbeddingStatistics(token_count=token_count)
    return types.EmbedContentResponse(
        embeddings=[types.ContentEmbedding(values=list(v), statistics=statistics) for v in vectors]
    )
