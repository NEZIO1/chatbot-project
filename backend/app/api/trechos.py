"""GET /v1/trechos/{trecho_id}: text of a cited chunk and the gazette it came from."""

from fastapi import APIRouter
from sqlalchemy import select

from app.api.cidades import nome_da_cidade
from app.api.common import (
    SessionDep,
    UuidPath,
    parse_uuid,
    problem_responses,
    trecho_nao_encontrado,
)
from app.api.schemas import Trecho, TrechoDiario
from app.db.models import Chunk, Diario

router = APIRouter(tags=["trechos"])


@router.get(
    "/trechos/{trecho_id}",
    operation_id="obterTrecho",
    summary="Texto de um trecho citado e dados do diário",
    responses=problem_responses(401, 404),
)
def obter_trecho(trecho_id: UuidPath, session: SessionDep) -> Trecho:
    chunk_id = parse_uuid(trecho_id, trecho_nao_encontrado())

    # Only the columns the response needs: `Chunk.embedding` is 768 floats and is never sent.
    # Chunks are public gazette text, so unlike conversations they are not scoped to a client.
    row = session.execute(
        select(
            Chunk.id, Chunk.texto, Diario.cidade_ibge, Diario.data, Diario.edicao, Diario.url_pdf
        )
        .join(Diario, Diario.id == Chunk.diario_id)
        .where(Chunk.id == chunk_id)
    ).one_or_none()
    if row is None:
        raise trecho_nao_encontrado()

    return Trecho(
        id=row.id,
        texto=row.texto,
        diario=TrechoDiario(
            cidade=nome_da_cidade(row.cidade_ibge),
            data=row.data,
            edicao=row.edicao,
            url_pdf=row.url_pdf,
        ),
    )
