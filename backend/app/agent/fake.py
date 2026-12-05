"""A deterministic stand-in for the agent, so the front can test streaming before the real one.

It does not read the question: the answer is fixed text. It does touch the database, to cite the
first chunk it finds, so the whole path (citation event, stored citations, `GET /v1/trechos/{id}`)
can be exercised end to end.
"""

from collections.abc import AsyncIterator

import anyio
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.agent.runner import AgentEvent, CitationEvent, DoneEvent, TokenEvent, ToolCallEvent
from app.api.cidades import nome_da_cidade
from app.api.schemas import Mensagem, Uso
from app.db.models import Chunk, Diario

# Pieces of the fixed answer. `[1]` goes before the final period when there is a citation.
_ANSWER_START = ["Esta é uma ", "resposta de teste ", "do agente falso"]
_ANSWER_END = "."
_CITATION_MARK = " [1]"


class FakeAgentRunner:
    """Emits `buscar_trechos`, a few tokens, one citation (if any chunk exists) and `done`.

    `token_delay_s` pauses before each event after the first, so streaming is visible by hand
    (`curl -N`). Tests leave it at zero.
    """

    def __init__(self, session: Session, token_delay_s: float = 0.0) -> None:
        self._session = session
        self._delay_s = token_delay_s

    async def run(self, pergunta: str, historico: list[Mensagem]) -> AsyncIterator[AgentEvent]:
        yield ToolCallEvent(ferramenta="buscar_trechos", argumentos={"consulta": pergunta})

        citation = await run_in_threadpool(self._first_citation)
        pieces = _ANSWER_START + ([_CITATION_MARK] if citation else []) + [_ANSWER_END]
        for piece in pieces:
            await self._pause()
            yield TokenEvent(texto=piece)

        if citation is not None:
            await self._pause()
            yield citation

        # Not real token counts: words in, pieces out. Deterministic, which is what matters here.
        words_in = len(pergunta.split()) + sum(len(m.conteudo.split()) for m in historico)
        await self._pause()
        yield DoneEvent(uso=Uso(tokens_entrada=words_in, tokens_saida=len(pieces)))

    async def _pause(self) -> None:
        if self._delay_s > 0:
            await anyio.sleep(self._delay_s)

    def _first_citation(self) -> CitationEvent | None:
        # "First" is defined by (gazette id, chunk order), so it never depends on storage order.
        row = self._session.execute(
            select(Chunk.id, Diario.cidade_ibge, Diario.data, Diario.url_pdf)
            .join(Diario, Diario.id == Chunk.diario_id)
            .order_by(Diario.id, Chunk.ordem)
            .limit(1)
        ).one_or_none()
        if row is None:
            return None
        return CitationEvent(
            n=1,
            trecho_id=row.id,
            cidade=nome_da_cidade(row.cidade_ibge),
            data=row.data,
            url_pdf=row.url_pdf,
        )
