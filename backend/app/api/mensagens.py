"""POST /v1/conversas/{conversa_id}/mensagens: send a question, get the agent's answer.

The same route answers in two formats, chosen by the `Accept` header (spec, section 4):
`text/event-stream` streams the answer as SSE, anything else gets one JSON `Mensagem`.

FastAPI 0.165 has its own SSE support (`EventSourceResponse`), but it is tied to a generator
endpoint with a fixed response class, so one route cannot also answer JSON. The stream here is a
plain `StreamingResponse`. An event is `event: <name>` + `data: <one line of JSON>` + a blank line;
JSON has no raw line breaks, so the framing is two f-string lines.

Order of work for one question:

1. the question is validated, stored and committed;
2. the agent runs (the commit above means a failure keeps the question);
3. on `DoneEvent` the answer is stored, and only then the `done` event goes out with its id.
"""

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.agent.fake import FakeAgentRunner
from app.agent.loop import ToolLoopRunner
from app.agent.runner import (
    AgentEvent,
    AgentRunner,
    CitationEvent,
    DoneEvent,
    ErrorEvent,
    TokenEvent,
)
from app.api.common import (
    ClientDep,
    SessionDep,
    SettingsDep,
    UuidPath,
    problem_responses,
)
from app.api.conversas import get_own_conversa
from app.api.schemas import Citacao, EventoDone, NovaMensagem, Problema, Uso
from app.api.schemas import Mensagem as MensagemSchema
from app.config import Settings
from app.db import models
from app.errors import ProblemError, problem_body
from app.ingest.embeddings import Embedder
from app.llm.base import LLMClient
from app.llm.vertex import VertexLLMClient
from app.llm.vertex_embeddings import VertexEmbedder
from app.ratelimit import rate_limited

logger = logging.getLogger(__name__)

router = APIRouter(tags=["conversas"])

EVENT_STREAM = "text/event-stream"

# Pause of the fake agent between events, so streaming is visible by hand with `curl -N`. It goes
# away together with the fake. Tests set it to zero.
FAKE_TOKEN_DELAY_S = 0.08

# What the client sees when the agent fails. Fixed texts on purpose: the real reason (provider
# message, stack trace) goes to the log, never to the response.
UNAVAILABLE_DETAIL = "O assistente está indisponível no momento. Tente novamente em instantes."
TIMEOUT_DETAIL = "O assistente demorou demais para responder. Tente novamente."
INTERNAL_DETAIL = "Erro interno do servidor. Tente novamente em instantes."


# The provider clients of the real agent, built on the first question and kept for the life of the
# process: a client holds a connection pool and the embedder holds the pacer of the token quota, and
# both only work as intended when every request shares them. Keyed by the settings they are built
# from, so another configuration (a test) never gets clients made for this one. The key holds
# whether an API key is set, never the key itself.
_providers_lock = threading.Lock()
_providers: dict[tuple[object, ...], tuple[LLMClient, Embedder]] = {}


def _vertex_providers(settings: Settings) -> tuple[LLMClient, Embedder]:
    key = (
        settings.gemini_api_key is not None,
        settings.gcp_project_id,
        settings.llm_model,
        settings.llm_location,
        settings.llm_thinking_level,
        settings.embedding_model,
        settings.embedding_location,
        settings.embedding_dim,
        settings.embedding_concorrencia,
        settings.embedding_tokens_por_minuto,
    )
    with _providers_lock:
        if key not in _providers:
            _providers[key] = (
                VertexLLMClient.from_settings(settings),
                VertexEmbedder.from_settings(settings),
            )
        return _providers[key]


def get_agent_runner(session: SessionDep, settings: SettingsDep) -> AgentRunner:
    """The agent that answers questions: the real one with `GEMINI_API_KEY` or `GCP_PROJECT_ID`.

    The adapters pick the provider (the API key wins over Vertex). With neither variable it is the
    fake agent, so the front and the tests run with no Google credential. Tests override this
    dependency to plug in a scripted runner.
    """
    if not settings.real_providers_enabled:
        return FakeAgentRunner(session, token_delay_s=FAKE_TOKEN_DELAY_S)
    llm, embedder = _vertex_providers(settings)
    return ToolLoopRunner(session, llm, embedder, settings)


RunnerDep = Annotated[AgentRunner, Depends(get_agent_runner)]


# --- content negotiation -----------------------------------------------------------------------


def _quality(ranges: list[tuple[str, float]], media_type: str) -> float:
    """Quality (q) the client gives to `media_type`: the q of its most specific matching range."""
    best_specificity, best_quality = -1, 0.0
    for media_range, quality in ranges:
        if media_range == media_type:
            specificity = 2
        elif media_range == media_type.split("/")[0] + "/*":
            specificity = 1
        elif media_range == "*/*":
            specificity = 0
        else:
            continue
        if specificity > best_specificity:
            best_specificity, best_quality = specificity, quality
    return best_quality


def wants_event_stream(accept: str | None) -> bool:
    """True when the `Accept` header prefers SSE over JSON (RFC 9110, section 12.5.1).

    SSE only wins with a strictly higher quality than JSON. A missing header, `*/*` or a header
    that offers neither gets JSON: it is the default, and the contract documents no 406.
    """
    ranges: list[tuple[str, float]] = []
    for part in (accept or "").split(","):
        media_range, *params = (piece.strip() for piece in part.split(";"))
        quality = 1.0
        for param in params:
            name, _, value = param.partition("=")
            if name.strip().lower() == "q":
                try:
                    quality = min(max(float(value), 0.0), 1.0)
                except ValueError:
                    pass  # unreadable q: keep the default of 1
        if media_range:
            ranges.append((media_range.lower(), quality))
    return _quality(ranges, EVENT_STREAM) > _quality(ranges, "application/json")


# --- the question ------------------------------------------------------------------------------


def validar_pergunta(conteudo: str, max_caracteres: int) -> str:
    """The question as it is stored and sent to the agent, or a 422 with a Portuguese detail.

    Surrounding whitespace is dropped first: a question of only spaces is empty, and a trailing
    newline does not count against the limit. NUL characters are dropped too, because Postgres
    cannot store them in a text column and the insert would fail with a 500.
    """
    pergunta = conteudo.replace("\x00", "").strip()
    if not pergunta:
        raise ProblemError(422, "A pergunta não pode ser vazia.")
    if len(pergunta) > max_caracteres:
        raise ProblemError(422, f"A pergunta pode ter no máximo {max_caracteres} caracteres.")
    return pergunta


# --- database steps (blocking: always called through run_in_threadpool) ---------------------------


def _load_context(session: Session, conversa_id: UUID, limit: int) -> list[MensagemSchema]:
    """The `limit` most recent messages of the conversation, oldest first."""
    rows = session.scalars(
        select(models.Mensagem)
        .where(models.Mensagem.conversa_id == conversa_id)
        .order_by(models.Mensagem.criada_em.desc(), models.Mensagem.id.desc())
        .limit(limit)
    ).all()
    return [MensagemSchema.from_row(row) for row in reversed(rows)]


def _save_question(session: Session, conversa_id: UUID, pergunta: str) -> None:
    # `criada_em` is set here, not left to the column default. The default is the time the
    # transaction started, so two rows written in one transaction tie, and a tie leaves the order
    # of the conversation undefined. That is exactly the case of the tests, which run inside one
    # outer transaction. An explicit timestamp keeps the order independent of how commits fall.
    session.add(
        models.Mensagem(
            conversa_id=conversa_id,
            papel="usuario",
            conteudo=pergunta,
            criada_em=datetime.now(UTC),
        )
    )
    session.commit()


def _save_answer(
    session: Session,
    conversa_id: UUID,
    conteudo: str,
    citacoes: list[Citacao],
    uso: Uso,
) -> MensagemSchema:
    row = models.Mensagem(
        conversa_id=conversa_id,
        papel="assistente",
        conteudo=conteudo,
        citacoes=[citation.model_dump(mode="json") for citation in citacoes],
        uso_tokens=uso.model_dump(),
        criada_em=datetime.now(UTC),
    )
    session.add(row)
    session.commit()
    # Built here, inside the worker thread, while the row is still attached to the session.
    return MensagemSchema.from_row(row)


# --- running the agent -------------------------------------------------------------------------

# An event ready to go out: its SSE name and its payload (a contract schema).
WireEvent = tuple[str, BaseModel]


def _error(status: int, detail: str) -> WireEvent:
    return "error", Problema.model_validate(problem_body(status, detail))


class AnswerRun:
    """One run of the agent for one question.

    `events()` yields what goes on the wire, in order, and always ends with `done` or `error`.
    It is the only place that talks to the runner, so JSON and SSE share the same rules for
    timeout, failure and persistence. After `done`, `saved` holds the stored answer.
    """

    def __init__(
        self,
        *,
        runner: AgentRunner,
        session: Session,
        conversa_id: UUID,
        pergunta: str,
        historico: list[MensagemSchema],
        timeout_s: float,
    ) -> None:
        self._runner = runner
        self._session = session
        self._conversa_id = conversa_id
        self._pergunta = pergunta
        self._historico = historico
        self._timeout_s = timeout_s
        self.saved: MensagemSchema | None = None

    async def events(self) -> AsyncIterator[WireEvent]:
        texts: list[str] = []
        citations: list[Citacao] = []
        # One deadline for the whole question, not one per event: the 60 s of the spec is the
        # total time, however many events arrive.
        deadline = anyio.current_time() + self._timeout_s
        stream: AsyncIterator[AgentEvent] | None = None
        try:
            while True:
                try:
                    # The timeout wraps one `await`, never a `yield`: a cancel scope that stays
                    # open across yields of an async generator breaks when it is closed early.
                    with anyio.move_on_after(max(0.0, deadline - anyio.current_time())) as scope:
                        if stream is None:  # inside the try: `run` may fail before its first event
                            stream = self._runner.run(self._pergunta, self._historico)
                        event = await anext(stream, None)
                except Exception:
                    logger.exception("Agent run failed (conversa %s)", self._conversa_id)
                    yield _error(503, UNAVAILABLE_DETAIL)
                    return
                if scope.cancelled_caught:
                    logger.error("Agent run timed out (conversa %s)", self._conversa_id)
                    yield _error(503, TIMEOUT_DETAIL)
                    return

                if event is None:
                    logger.error("Agent ended without done (conversa %s)", self._conversa_id)
                    yield _error(503, UNAVAILABLE_DETAIL)
                    return
                if isinstance(event, ErrorEvent):
                    logger.error("Agent reported an error: %s", event.reason)
                    yield _error(503, UNAVAILABLE_DETAIL)
                    return

                if isinstance(event, DoneEvent):
                    try:
                        self.saved = await run_in_threadpool(
                            _save_answer,
                            self._session,
                            self._conversa_id,
                            "".join(texts),
                            citations,
                            event.uso,
                        )
                    except Exception:
                        logger.exception(
                            "Could not store the answer (conversa %s)", self._conversa_id
                        )
                        yield _error(500, INTERNAL_DETAIL)
                        return
                    yield "done", EventoDone(mensagem_id=self.saved.id, uso=event.uso)
                    return

                if isinstance(event, TokenEvent):
                    texts.append(event.texto)
                elif isinstance(event, CitationEvent):
                    citations.append(event)
                yield event.name, event
        finally:
            # Also runs when the client disconnects: stop the agent instead of leaving it
            # running. Shielded, so the cleanup is not itself cancelled.
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                with anyio.CancelScope(shield=True):
                    await aclose()


async def _sse_body(answer: AnswerRun) -> AsyncIterator[bytes]:
    async with aclosing(answer.events()) as events:
        async for name, data in events:
            yield f"event: {name}\ndata: {data.model_dump_json()}\n\n".encode()


async def _json_answer(answer: AnswerRun) -> MensagemSchema:
    async with aclosing(answer.events()) as events:
        async for name, data in events:
            if name == "error":
                assert isinstance(data, Problema)
                raise ProblemError(data.status, data.detail or "")
    assert answer.saved is not None  # the run ended with `done`, which stores the answer
    return answer.saved


# --- the endpoint ------------------------------------------------------------------------------


@router.post(
    "/conversas/{conversa_id}/mensagens",
    operation_id="enviarMensagem",
    summary="Envia uma pergunta e recebe a resposta do agente",
    # The 200 body is a `Mensagem` for JSON. The handler may also return a StreamingResponse, which
    # FastAPI sends as it is, so the response model is stated here and not taken from the
    # return annotation.
    response_model=MensagemSchema,
    responses={
        200: {
            "description": "Resposta do agente",
            "content": {EVENT_STREAM: {"schema": {"type": "string"}}},
        },
        **problem_responses(401, 404, 422, 429, 503),
    },
    dependencies=[Depends(rate_limited("enviar_mensagem"))],
)
async def enviar_mensagem(
    request: Request,
    conversa_id: UuidPath,
    body: NovaMensagem,
    client: ClientDep,
    session: SessionDep,
    settings: SettingsDep,
    runner: RunnerDep,
) -> MensagemSchema | StreamingResponse:
    conversa = await run_in_threadpool(get_own_conversa, session, client, conversa_id)
    pergunta = validar_pergunta(body.conteudo, settings.max_caracteres_pergunta)
    conversa_uuid = conversa.id

    # The context is read before the question is stored, so it never contains the question.
    historico = await run_in_threadpool(
        _load_context, session, conversa_uuid, settings.mensagens_contexto
    )
    # Committed before the agent runs: if the agent fails or times out, the question stays.
    await run_in_threadpool(_save_question, session, conversa_uuid, pergunta)

    answer = AnswerRun(
        runner=runner,
        session=session,
        conversa_id=conversa_uuid,
        pergunta=pergunta,
        historico=historico,
        timeout_s=float(settings.timeout_pergunta_s),
    )
    if wants_event_stream(request.headers.get("accept")):
        return StreamingResponse(
            _sse_body(answer),
            media_type=EVENT_STREAM,
            # Tell proxies not to hold the stream back: events must reach the client one by one.
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return await _json_answer(answer)
