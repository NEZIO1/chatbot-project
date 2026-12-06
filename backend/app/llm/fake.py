"""A deterministic LLMClient for tests: it plays back responses that were programmed upfront."""

from collections import deque
from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from app.llm.base import ChatMessage, LLMEvent, LLMResponseError, ToolSpec


@dataclass(frozen=True)
class LLMCall:
    """One call received by the fake, for assertions."""

    system: str
    user: str
    schema: type[BaseModel]


@dataclass(frozen=True)
class StreamChatCall:
    """One `stream_chat` call received by the fake, for assertions.

    `messages` and `tools` are snapshots (tuples): the agent loop keeps appending to its own list
    between rounds, and the record must show what each call actually received.
    """

    system: str
    messages: tuple[ChatMessage, ...]
    tools: tuple[ToolSpec, ...]


class FakeLLMClient:
    """Answers each call with the next programmed response, like a real adapter would.

    `complete_json` consumes `responses`: raw strings, validated against the schema. They are raw
    on purpose, so a test can queue broken JSON followed by a good answer and exercise the retry
    logic of the caller.

    `stream_chat` consumes `rounds`: one list of events per call, yielded in order. An item that
    is an exception instance is raised when the stream reaches it, which simulates a provider that
    fails before or in the middle of a round (`[TextDelta("a"), LLMProviderError("...")]`).

    Running out of responses or rounds raises `RuntimeError` (not an `LLMError`): a test that
    triggers more calls than it programmed should fail loudly, not look like a model failure.
    """

    def __init__(
        self,
        responses: Iterable[str] = (),
        rounds: Iterable[Sequence[LLMEvent | Exception]] = (),
    ) -> None:
        self._responses = deque(responses)
        self._rounds = deque(rounds)
        self.calls: list[LLMCall] = []
        self.stream_calls: list[StreamChatCall] = []

    def complete_json[T: BaseModel](self, system: str, user: str, schema: type[T]) -> T:
        self.calls.append(LLMCall(system=system, user=user, schema=schema))
        if not self._responses:
            raise RuntimeError(
                f"FakeLLMClient has no programmed response left for call #{len(self.calls)}"
            )
        raw = self._responses.popleft()
        try:
            return schema.model_validate_json(raw)
        except ValidationError as exc:
            # Only the count: pydantic's own message quotes the input, which may be gazette text.
            raise LLMResponseError(
                f"Output does not match {schema.__name__} ({exc.error_count()} validation errors)"
            ) from exc

    def stream_chat(
        self, system: str, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]
    ) -> AsyncIterator[LLMEvent]:
        # Recorded here, not on first iteration, so a test can assert on a call it never consumed.
        self.stream_calls.append(
            StreamChatCall(system=system, messages=tuple(messages), tools=tuple(tools))
        )
        round_ = self._rounds.popleft() if self._rounds else None
        return self._play(round_, len(self.stream_calls))

    async def _play(
        self, round_: Sequence[LLMEvent | Exception] | None, call_number: int
    ) -> AsyncIterator[LLMEvent]:
        if round_ is None:
            raise RuntimeError(
                f"FakeLLMClient has no programmed round left for stream_chat call #{call_number}"
            )
        for item in round_:
            if isinstance(item, Exception):
                raise item
            yield item
