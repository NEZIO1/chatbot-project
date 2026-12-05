"""A deterministic LLMClient for tests: it plays back raw responses that were programmed upfront."""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from app.llm.base import LLMResponseError


@dataclass(frozen=True)
class LLMCall:
    """One call received by the fake, for assertions."""

    system: str
    user: str
    schema: type[BaseModel]


class FakeLLMClient:
    """Answers each call with the next programmed raw string, validated like a real adapter would.

    Responses are raw text on purpose, so a test can queue broken JSON followed by a good answer
    and exercise the retry logic of the caller. Running out of responses raises `RuntimeError`
    (not `LLMResponseError`): a test that triggers more calls than it programmed should fail loudly.
    """

    def __init__(self, responses: Iterable[str] = ()) -> None:
        self._responses = deque(responses)
        self.calls: list[LLMCall] = []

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
