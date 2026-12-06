"""The interface the rest of the code uses to talk to a language model.

No module outside `app/llm/` imports a provider SDK. A provider adapter (`app.llm.vertex`)
implements this Protocol; tests use `app.llm.fake.FakeLLMClient`.

Two ways to use a model:

- `complete_json`: one shot, JSON answer validated against a Pydantic schema. Synchronous, because
  the ingestion pipeline is.
- `stream_chat`: a chat turn with tool calling, streamed as neutral events. Asynchronous, because
  the API streams to the browser. The caller owns the tool loop: it runs the tools the model asks
  for, appends the results as messages and calls `stream_chat` again.
"""

from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, Self

from pydantic import BaseModel


class LLMError(Exception):
    """Base class of every error the LLM layer raises, so a caller can catch them all at once."""


class LLMResponseError(LLMError):
    """The model answered, but its output does not parse into the requested schema.

    Callers may retry on this error: a new sample can be valid. Transport and service errors (the
    provider is down, a quota was hit) are a different thing and must NOT use this class.
    The message is meant for logs, so it must not repeat the prompt or the model output.
    """


class LLMProviderError(LLMError):
    """The provider could not serve the request: unavailable, quota, rejected request, timeout.

    Raised after the adapter's own retries (HTTP 429, 5xx and network errors) are exhausted, or at
    once for an error that retrying cannot fix (any other 4xx). The message carries the HTTP status
    and the provider's status name, never the prompt or the model output.
    """


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may call. `parameters` is a JSON Schema object describing its arguments."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class TextDelta:
    """A piece of the model's answer text, in arrival order."""

    text: str


@dataclass(frozen=True)
class ToolCallRequest:
    """The model asks the caller to run a tool.

    `id` is unique within the conversation and ties the result (`ChatMessage.tool`) to the call.

    `provider_state` is an opaque blob the provider needs back on the next turn (for Gemini 3, the
    thought signature: without it, a multi-turn function call fails with HTTP 400). The caller must
    not read or edit it. It only has to keep the whole `ToolCallRequest` and replay it, untouched,
    in `ChatMessage.assistant(tool_calls=...)`. It stays out of `repr` because it can be large.
    """

    id: str
    name: str
    args: dict[str, Any]
    provider_state: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class UsageReport:
    """Tokens billed for one model call. `tokens_saida` includes the model's thinking tokens."""

    tokens_entrada: int
    tokens_saida: int

    def __add__(self, other: "UsageReport") -> "UsageReport":
        return UsageReport(
            self.tokens_entrada + other.tokens_entrada, self.tokens_saida + other.tokens_saida
        )


LLMEvent = TextDelta | ToolCallRequest | UsageReport

Role = Literal["user", "assistant", "tool"]


@dataclass(frozen=True)
class ChatMessage:
    """One message of the conversation sent to the model. Build it with the factory methods.

    - `user`: text from the person.
    - `assistant`: text from the model and/or the tool calls it made in that turn.
    - `tool`: the result of one tool call, as a dict. Results of parallel calls are consecutive
      `tool` messages, in the order of the calls.
    """

    role: Role
    content: str = ""
    tool_calls: tuple[ToolCallRequest, ...] = ()  # assistant only
    tool_call_id: str | None = None  # tool only
    tool_name: str | None = None  # tool only
    result: dict[str, Any] | None = None  # tool only

    def __post_init__(self) -> None:
        # Fail where the message is built, not deep inside a provider adapter.
        tool_fields = (self.tool_call_id, self.tool_name, self.result)
        if self.role == "tool":
            if any(value is None for value in tool_fields):
                raise ValueError("tool message needs tool_call_id, tool_name and result")
            if self.content or self.tool_calls:
                raise ValueError("tool message carries its data in result, not in content")
            return
        if any(value is not None for value in tool_fields):
            raise ValueError(f"{self.role} message cannot have tool_call_id, tool_name or result")
        if self.role == "user" and self.tool_calls:
            raise ValueError("user message cannot have tool_calls")
        if self.role == "assistant" and not (self.content or self.tool_calls):
            raise ValueError("assistant message needs text or tool_calls")

    @classmethod
    def user(cls, content: str) -> Self:
        return cls(role="user", content=content)

    @classmethod
    def assistant(cls, content: str = "", tool_calls: Iterable[ToolCallRequest] = ()) -> Self:
        return cls(role="assistant", content=content, tool_calls=tuple(tool_calls))

    @classmethod
    def tool(cls, *, tool_call_id: str, tool_name: str, result: dict[str, Any]) -> Self:
        return cls(role="tool", tool_call_id=tool_call_id, tool_name=tool_name, result=result)


class LLMClient(Protocol):
    """Talks to a language model: JSON answers (`complete_json`) and tool-calling chat."""

    def complete_json[T: BaseModel](self, system: str, user: str, schema: type[T]) -> T:
        """Return the model's answer as an instance of `schema`.

        Raises `LLMResponseError` when the output is not valid JSON or does not match `schema`,
        and `LLMProviderError` when the provider fails.
        To get a list, wrap it in a model (`{"items": [...]}`), because the root must be an object.
        """
        ...

    def stream_chat(
        self, system: str, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]
    ) -> AsyncIterator[LLMEvent]:
        """Run one model turn and yield its events in the order they arrive.

        The events are `TextDelta` (answer text), `ToolCallRequest` (the model wants a tool run)
        and, last, one `UsageReport`. A turn that asks for tools ends after its `ToolCallRequest`s:
        the caller runs them and calls `stream_chat` again with the results appended. `tools` may
        be empty, which forbids tool calls.

        Raises `LLMProviderError` when the provider fails and `LLMResponseError` when it answers
        with something unusable (blocked, malformed tool call). The adapter retries transient
        failures by itself, but only until the first event is yielded: a stream that already
        delivered text cannot be replayed, so a later failure reaches the caller as is.
        """
        ...
