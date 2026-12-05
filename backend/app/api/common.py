"""Helpers shared by the routers of `app/api`."""

import uuid
from typing import Annotated, Any

from fastapi import Depends, Path
from sqlalchemy.orm import Session

from app.api.schemas import Problema
from app.auth import require_client
from app.config import Settings, get_settings
from app.db.models import ApiClient
from app.db.session import get_session
from app.errors import ProblemError

# FastAPI resolves a dependency once per request, so the router-level `require_client` and the
# handler that asks for `ClientDep` share the same lookup and the same Session.
SessionDep = Annotated[Session, Depends(get_session)]
ClientDep = Annotated[ApiClient, Depends(require_client)]
SettingsDep = Annotated[Settings, Depends(get_settings)]

# Path parameter that holds a UUID. It is declared as a string (with `format: uuid` in the OpenAPI
# document) and parsed by `parse_uuid`, because the contract documents no 422 for these routes:
# an id that is not a UUID can never exist, so the answer is the same 404 as for a missing one.
UuidPath = Annotated[str, Path(json_schema_extra={"format": "uuid"})]


def parse_uuid(value: str, not_found: ProblemError) -> uuid.UUID:
    """Return `value` as a UUID, or raise `not_found` when it is not one."""
    try:
        return uuid.UUID(value)
    except ValueError:
        raise not_found from None


def conversa_nao_encontrada() -> ProblemError:
    # One message for "does not exist" and "belongs to another client": the client must not be
    # able to tell them apart (spec, section 4).
    return ProblemError(404, "Conversa não encontrada.")


def mensagem_nao_encontrada() -> ProblemError:
    return ProblemError(404, "Mensagem não encontrada.")


def trecho_nao_encontrado() -> ProblemError:
    return ProblemError(404, "Trecho não encontrado.")


_PROBLEM_DESCRIPTIONS = {
    401: "Chave ausente ou inválida",
    404: "Recurso inexistente ou de outro cliente",
    422: "Entrada inválida",
    429: "Limite de requisições por minuto excedido",
    503: "Modelo de linguagem indisponível ou tempo esgotado",
}

_RETRY_AFTER_HEADER = {
    "Retry-After": {
        "description": "Segundos até poder tentar de novo",
        "schema": {"type": "integer"},
    }
}


def problem_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """`responses=` argument that documents error statuses (all are Problem Details)."""
    responses: dict[int | str, dict[str, Any]] = {}
    for status in statuses:
        responses[status] = {"description": _PROBLEM_DESCRIPTIONS[status], "model": Problema}
        if status == 429:
            responses[status]["headers"] = _RETRY_AFTER_HEADER
    return responses
