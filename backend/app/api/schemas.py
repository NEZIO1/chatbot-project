"""Pydantic models of the API, named after the schemas in `contracts/openapi.yaml`.

The contract is the source of truth: a field here that the contract does not have (or the other
way around) is a bug. `tests/api/` validates real responses against the contract.
"""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_serializer

from app.db import models


class Problema(BaseModel):
    """Problem Details (RFC 9457). `detail` is in Portuguese, ready to show to the user."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None


class Cidade(BaseModel):
    ibge: str
    nome: str
    uf: str
    total_diarios: int
    # Required but nullable: a city with no gazette yet answers `null`, never omits the key.
    ultimo_diario: date | None


class ListaCidades(BaseModel):
    cidades: list[Cidade]


class Citacao(BaseModel):
    n: int
    trecho_id: UUID
    cidade: str
    data: date
    url_pdf: str


class Uso(BaseModel):
    tokens_entrada: int
    tokens_saida: int


class Mensagem(BaseModel):
    id: UUID
    papel: Literal["usuario", "assistente"]
    conteudo: str
    citacoes: list[Citacao]
    feedback: Literal["positivo", "negativo"] | None = None
    uso: Uso | None = None
    criada_em: datetime

    @model_serializer(mode="wrap")
    def _omit_empty_uso(self, handler):
        # In the contract `uso` is optional but NOT nullable, so a message without token usage
        # (every user message) must leave the key out. `feedback` is nullable and stays as null.
        data: dict[str, Any] = handler(self)
        if data.get("uso") is None:
            data.pop("uso", None)
        return data

    @classmethod
    def from_row(cls, row: models.Mensagem) -> "Mensagem":
        """Build the API model from a database row (the column is `uso_tokens`, the field `uso`)."""
        return cls(
            id=row.id,
            papel=row.papel,
            conteudo=row.conteudo,
            citacoes=row.citacoes or [],
            feedback=row.feedback,
            uso=row.uso_tokens,
            criada_em=row.criada_em,
        )


class ConversaResumo(BaseModel):
    id: UUID
    criada_em: datetime


class Conversa(ConversaResumo):
    mensagens: list[Mensagem]


class NovaMensagem(BaseModel):
    # No length constraint here on purpose. A `Field(min_length=...)` would make FastAPI answer
    # with the generic 422. The handler checks the length instead, against
    # `Settings.max_caracteres_pergunta`, so the front gets a specific Portuguese `detail`.
    conteudo: str


class EventoDone(BaseModel):
    """Payload of the SSE `done` event: the id of the stored answer and the token usage."""

    mensagem_id: UUID
    uso: Uso


class Feedback(BaseModel):
    nota: Literal["positivo", "negativo"]
    comentario: str | None = Field(default=None, max_length=500)


class TrechoDiario(BaseModel):
    cidade: str
    data: date
    edicao: str | None = None
    url_pdf: str


class Trecho(BaseModel):
    id: UUID
    texto: str
    diario: TrechoDiario
