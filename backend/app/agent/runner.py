"""Interface between the messages endpoint and whatever answers the question.

`AgentRunner` is the seam. `ToolLoopRunner` (`app/agent/loop.py`) is the real agent: a tool-calling
loop over `LLMClient`. `FakeAgentRunner` stands in when no Google project is configured, so the
front can build the streaming UI and the tests run without credentials.

Events carry the fields of the `Evento*` schemas of `contracts/openapi.yaml`, except `done`: the
runner does not store anything, so it cannot know the id of the stored message. `DoneEvent` only
reports the token usage. The endpoint stores the answer and builds the `done` payload (id + usage)
itself.
"""

from collections.abc import AsyncIterator
from typing import ClassVar, Literal, Protocol

from pydantic import BaseModel

from app.api.schemas import Citacao, Mensagem, Uso


class ToolCallEvent(BaseModel):
    """The agent called a tool (the front shows it as a status line)."""

    name: ClassVar[str] = "tool_call"

    # Same values as the `EventoToolCall` enum in the contract.
    ferramenta: Literal["buscar_trechos", "consultar_licitacoes", "ler_trecho"]
    argumentos: dict[str, object]


class TokenEvent(BaseModel):
    """A piece of the answer text."""

    name: ClassVar[str] = "token"

    texto: str


class CitationEvent(Citacao):
    """A citation the agent stands by. Same fields as `Citacao` (schema `EventoCitation`)."""

    name: ClassVar[str] = "citation"


class DoneEvent(BaseModel):
    """The agent finished. Always the last event of a successful run."""

    name: ClassVar[str] = "done"

    uso: Uso


class ErrorEvent(BaseModel):
    """The agent gave up (for example, the model provider is down).

    `reason` is for the server log only. It is never sent to the client, because it may carry
    internal details (provider messages, paths). The client gets a fixed Portuguese message.
    """

    name: ClassVar[str] = "error"

    reason: str


AgentEvent = ToolCallEvent | TokenEvent | CitationEvent | DoneEvent | ErrorEvent


class AgentRunner(Protocol):
    """Answers one question.

    `historico` holds the most recent earlier messages of the conversation, oldest first; the
    question being asked is not in it. The run ends with `DoneEvent` (success) or `ErrorEvent`.
    Raising an exception also counts as a failure. The caller enforces the time limit.
    """

    def run(self, pergunta: str, historico: list[Mensagem]) -> AsyncIterator[AgentEvent]: ...
