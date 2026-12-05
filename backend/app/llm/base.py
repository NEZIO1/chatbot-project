"""The interface the rest of the code uses to talk to a language model.

No module outside `app/llm/` imports a provider SDK. A provider adapter (task A1) implements this
Protocol; tests use `app.llm.fake.FakeLLMClient`.
"""

from typing import Protocol

from pydantic import BaseModel


class LLMResponseError(Exception):
    """The model answered, but its output does not parse into the requested schema.

    Callers may retry on this error: a new sample can be valid. Transport and service errors (the
    provider is down, a quota was hit) are a different thing and must NOT use this class.
    The message is meant for logs, so it must not repeat the prompt or the model output.
    """


class LLMClient(Protocol):
    """Asks a model for a JSON answer and validates it against a Pydantic schema."""

    def complete_json[T: BaseModel](self, system: str, user: str, schema: type[T]) -> T:
        """Return the model's answer as an instance of `schema`.

        Raises `LLMResponseError` when the output is not valid JSON or does not match `schema`.
        To get a list, wrap it in a model (`{"items": [...]}`), because the root must be an object.
        """
        ...
