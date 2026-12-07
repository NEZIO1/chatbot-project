"""The agent loop: the model asks for tools, the server runs them, the model answers (spec, 7).

`ToolLoopRunner` implements `AgentRunner` (see `app/agent/runner.py`). For one question:

1. each round calls `llm.stream_chat(system, messages, TOOL_SPECS)`. The text the model writes goes
   out as `TokenEvent`s as it arrives. A tool call it asks for is announced with a `ToolCallEvent`;
2. the tools of the round run in a worker thread, one after the other, and their results join the
   messages as `tool` messages. The next round starts. A round without tool calls is the answer;
3. after `agente_max_rodadas` rounds that asked for tools, one last call goes WITHOUT tools and with
   a notice in the system prompt, so the model has to answer with what it has;
4. with the whole text out, the `[n]` markers are validated (`app/agent/citations.py`): one
   `CitationEvent` per source that exists, then `DoneEvent` with the usage of all rounds.

Failures of the provider (`LLMError`, which includes the embedding provider) and of the database
end the run with an `ErrorEvent`, whose `reason` is for the log: it never carries a query or its
parameters. Anything else is a bug and propagates; the endpoint logs it and answers 503 too.
"""

import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import aclosing
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.agent.citations import extrair_citacoes
from app.agent.fontes import Fontes
from app.agent.prompt import AVISO_ULTIMA_RODADA, montar_prompt_de_sistema
from app.agent.runner import (
    AgentEvent,
    DoneEvent,
    ErrorEvent,
    TokenEvent,
    ToolCallEvent,
)
from app.agent.tools import TOOL_SPECS, executar_ferramenta
from app.api.schemas import Mensagem, Uso
from app.config import Settings
from app.ingest.embeddings import Embedder
from app.llm.base import (
    ChatMessage,
    LLMClient,
    LLMError,
    TextDelta,
    ToolCallRequest,
    UsageReport,
)

logger = logging.getLogger(__name__)

# Brazil has had no daylight saving time since 2019, so a fixed UTC-3 is Brasília time. Not
# `ZoneInfo("America/Sao_Paulo")`: the slim image has no tz database. "Today" must be the date of
# the reader, not the UTC date of the server, which is already tomorrow after 21h.
_BRASILIA = timezone(timedelta(hours=-3), "BRT")

# The tools the front knows (`EventoToolCall`). A call to any other name is still answered, with
# an error for the model, but it is not announced.
_FERRAMENTAS_CONHECIDAS = frozenset(spec.name for spec in TOOL_SPECS)


def _hoje() -> date:
    return datetime.now(_BRASILIA).date()


def _historico_como_mensagens(historico: Sequence[Mensagem]) -> list[ChatMessage]:
    """The earlier messages of the conversation as plain text messages for the model.

    Only the text: the citations and the tool results of those answers are gone, and so is their
    numbering of sources (the prompt tells the model that).
    """
    mensagens: list[ChatMessage] = []
    for mensagem in historico:
        texto = mensagem.conteudo.strip()
        if not texto:  # a message without text has nothing to tell the model
            continue
        if mensagem.papel == "usuario":
            mensagens.append(ChatMessage.user(texto))
        else:
            mensagens.append(ChatMessage.assistant(texto))
    return mensagens


def _descrever_erro_de_banco(erro: SQLAlchemyError) -> str:
    """What is safe to log of a database error: class names and the driver's own message.

    `str(erro)` is not: SQLAlchemy puts the SQL and its parameters in it, and the parameters are
    the question of the user and the 768 numbers of its embedding.
    """
    original = erro.orig if isinstance(erro, DBAPIError) else None
    if original is None:
        return type(erro).__name__
    return f"{type(erro).__name__} ({type(original).__name__}: {original})"


class ToolLoopRunner:
    """Answers a question by looping between the model and the tools. One instance per request.

    `hoje` gives the date written in the system prompt; the default is today in Brasília, tests
    pass a fixed day.
    """

    def __init__(
        self,
        session: Session,
        llm: LLMClient,
        embedder: Embedder,
        settings: Settings,
        *,
        hoje: Callable[[], date] = _hoje,
    ) -> None:
        self._session = session
        self._llm = llm
        self._embedder = embedder
        self._max_rodadas = settings.agente_max_rodadas
        self._hoje = hoje

    async def run(self, pergunta: str, historico: list[Mensagem]) -> AsyncIterator[AgentEvent]:
        # aclosing: if the client goes away, closing this generator closes the inner ones too, down
        # to the stream of the provider.
        async with aclosing(self._answer(pergunta, historico)) as events:
            try:
                async for event in events:
                    yield event
            except LLMError as erro:
                logger.exception("LLM call failed: %s", type(erro).__name__)
                yield ErrorEvent(reason=f"{type(erro).__name__}: {erro}")
            except SQLAlchemyError as erro:
                detalhe = _descrever_erro_de_banco(erro)
                # No traceback: it would repeat the SQL parameters that `detalhe` leaves out.
                logger.error("Database error while running a tool: %s", detalhe)
                yield ErrorEvent(reason=f"database error: {detalhe}")

    async def _answer(self, pergunta: str, historico: list[Mensagem]) -> AsyncIterator[AgentEvent]:
        fontes = Fontes()  # one per question: the numbering starts again at 1
        system = montar_prompt_de_sistema(self._hoje())
        mensagens = [*_historico_como_mensagens(historico), ChatMessage.user(pergunta)]
        uso = UsageReport(0, 0)
        # Every piece of text sent to the client, over all rounds: it is what the endpoint stores,
        # so it is also what the citations are read from.
        emitido: list[str] = []

        for rodada in range(self._max_rodadas + 1):
            sem_ferramentas = rodada == self._max_rodadas
            texto_da_rodada: list[str] = []
            chamadas: list[ToolCallRequest] = []

            stream = self._llm.stream_chat(
                system + AVISO_ULTIMA_RODADA if sem_ferramentas else system,
                mensagens,
                [] if sem_ferramentas else TOOL_SPECS,
            )
            async with aclosing(stream) as eventos:
                async for evento in eventos:
                    if isinstance(evento, TextDelta):
                        if not evento.text:
                            continue
                        if not texto_da_rodada and emitido and not emitido[-1][-1].isspace():
                            # Text before a tool call and the text after it are two paragraphs;
                            # glued, they would read "...buscar.Encontrei...".
                            emitido.append("\n\n")
                            yield TokenEvent(texto="\n\n")
                        texto_da_rodada.append(evento.text)
                        emitido.append(evento.text)
                        yield TokenEvent(texto=evento.text)
                    elif isinstance(evento, ToolCallRequest):
                        chamadas.append(evento)
                    else:
                        uso += evento

            if sem_ferramentas and chamadas:
                logger.warning(
                    "Model asked for a tool in the call that has none (%s)",
                    ", ".join(c.name for c in chamadas),
                )
                chamadas = []
            if not chamadas:
                break

            for chamada in chamadas:
                if chamada.name in _FERRAMENTAS_CONHECIDAS:
                    yield ToolCallEvent(ferramenta=chamada.name, argumentos=chamada.args)
            resultados = await run_in_threadpool(self._executar, chamadas, fontes)
            logger.info(
                "Round %d ran %d tool(s): %s; %d source(s) so far",
                rodada + 1,
                len(chamadas),
                ", ".join(c.name for c in chamadas),
                len(fontes),
            )

            # The assistant turn keeps the calls exactly as they came (`provider_state` inside),
            # then one result per call, in the order of the calls.
            mensagens.append(ChatMessage.assistant("".join(texto_da_rodada), chamadas))
            mensagens.extend(
                ChatMessage.tool(tool_call_id=c.id, tool_name=c.name, result=resultado)
                for c, resultado in zip(chamadas, resultados, strict=True)
            )

        texto = "".join(emitido)
        if not texto.strip():
            yield ErrorEvent(reason="the model finished without any text")
            return

        citacoes, invalidos = extrair_citacoes(texto, fontes)
        if invalidos:
            # Only the numbers: the text of an answer is not logged.
            logger.warning(
                "Answer cites %d source(s) that no tool returned in this question: %s "
                "(the question has %d source(s))",
                len(invalidos),
                ", ".join(f"[{n}]" for n in invalidos),
                len(fontes),
            )
        for citacao in citacoes:
            yield citacao
        yield DoneEvent(uso=Uso(tokens_entrada=uso.tokens_entrada, tokens_saida=uso.tokens_saida))

    def _executar(self, chamadas: list[ToolCallRequest], fontes: Fontes) -> list[dict[str, Any]]:
        """Runs the tools of one round, in order, in the worker thread that called it.

        All of them in one worker, one after the other: a SQLAlchemy session must not be used by
        two threads at once. The tools only read, so the transaction is rolled back at the end,
        which gives the connection back to the pool while the model thinks (the pool is small).
        """
        try:
            return [
                executar_ferramenta(
                    chamada.name,
                    chamada.args,
                    session=self._session,
                    embedder=self._embedder,
                    fontes=fontes,
                )
                for chamada in chamadas
            ]
        finally:
            self._session.rollback()
