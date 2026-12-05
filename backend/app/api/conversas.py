"""Conversations, their messages and the feedback on assistant answers.

Every query here is scoped to the authenticated client: a conversation (or a message) of another
client is answered exactly like one that does not exist, so ids of other clients cannot be probed.

`POST /v1/conversas/{conversa_id}/mensagens` (the agent endpoint) lives in `mensagens.py`.
"""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import (
    ClientDep,
    SessionDep,
    UuidPath,
    conversa_nao_encontrada,
    mensagem_nao_encontrada,
    parse_uuid,
    problem_responses,
)
from app.api.schemas import Conversa, ConversaResumo, Feedback, Mensagem
from app.db import models
from app.errors import ProblemError
from app.ratelimit import rate_limited

router = APIRouter(tags=["conversas"])


@router.post(
    "/conversas",
    status_code=201,
    operation_id="criarConversa",
    summary="Cria uma conversa",
    responses=problem_responses(401, 429),
    dependencies=[Depends(rate_limited("criar_conversa"))],
)
def criar_conversa(
    request: Request, response: Response, client: ClientDep, session: SessionDep
) -> ConversaResumo:
    conversa = models.Conversa(api_client_id=client.id)
    session.add(conversa)
    session.commit()

    # Path only, as the contract says. `url_path_for` builds it from the route, so the URL
    # cannot drift from `obter_conversa`.
    response.headers["Location"] = request.app.url_path_for(
        "obter_conversa", conversa_id=str(conversa.id)
    )
    return ConversaResumo(id=conversa.id, criada_em=conversa.criada_em)


@router.get(
    "/conversas/{conversa_id}",
    operation_id="obterConversa",
    summary="Conversa com todas as mensagens",
    responses=problem_responses(401, 404),
)
def obter_conversa(conversa_id: UuidPath, client: ClientDep, session: SessionDep) -> Conversa:
    conversa = get_own_conversa(session, client, conversa_id)

    # Explicit ORDER BY: the order of messages is part of the contract, not an accident of
    # how Postgres happens to read the table.
    mensagens = session.scalars(
        select(models.Mensagem)
        .where(models.Mensagem.conversa_id == conversa.id)
        .order_by(models.Mensagem.criada_em)
    ).all()

    return Conversa(
        id=conversa.id,
        criada_em=conversa.criada_em,
        mensagens=[Mensagem.from_row(m) for m in mensagens],
    )


@router.post(
    "/mensagens/{mensagem_id}/feedback",
    status_code=204,
    operation_id="avaliarMensagem",
    summary="Avalia uma resposta do agente",
    responses=problem_responses(401, 404, 422),
)
def avaliar_mensagem(
    mensagem_id: UuidPath, body: Feedback, client: ClientDep, session: SessionDep
) -> Response:
    message_id = parse_uuid(mensagem_id, mensagem_nao_encontrada())

    # Ownership comes from the conversation: join to it and filter by the authenticated client.
    mensagem = session.scalar(
        select(models.Mensagem)
        .join(models.Conversa, models.Conversa.id == models.Mensagem.conversa_id)
        .where(
            models.Mensagem.id == message_id,
            models.Conversa.api_client_id == client.id,
        )
    )
    if mensagem is None:
        raise mensagem_nao_encontrada()
    # Checked after ownership: a foreign user message must be a 404, not a 422 that confirms it
    # exists.
    if mensagem.papel != "assistente":
        raise ProblemError(422, "Só respostas do assistente podem ser avaliadas.")

    # Last rating wins. The comment goes with the rating it was written for, so a new rating
    # without comment clears the old one.
    mensagem.feedback = body.nota
    mensagem.feedback_comentario = body.comentario
    session.commit()
    return Response(status_code=204)


def get_own_conversa(
    session: Session, client: models.ApiClient, conversa_id: str
) -> models.Conversa:
    """The conversation, if it exists and belongs to `client`; the same 404 otherwise."""
    parsed = parse_uuid(conversa_id, conversa_nao_encontrada())
    conversa = session.scalar(
        select(models.Conversa).where(
            models.Conversa.id == parsed,
            models.Conversa.api_client_id == client.id,
        )
    )
    if conversa is None:
        raise conversa_nao_encontrada()
    return conversa
