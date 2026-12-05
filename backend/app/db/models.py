"""SQLAlchemy 2 models for the six tables of the spec (section 5).

Table and column names stay in Portuguese: they come from the domain (diario, trecho, licitacao).
Every schema change here needs a matching Alembic migration; tests/test_db.py fails otherwise.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.config import get_settings

# Explicit names for every constraint and index: Alembic can then drop them by name on downgrade,
# and the names in error messages are predictable.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Diario(Base):
    """One edition of a city's official gazette (Querido Diario). `hash` is the natural key."""

    __tablename__ = "diarios"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    cidade_ibge: Mapped[str] = mapped_column(String(7))
    data: Mapped[date] = mapped_column(Date)
    edicao: Mapped[str | None] = mapped_column(String(32))
    edicao_extra: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    url_pdf: Mapped[str] = mapped_column(Text)
    url_txt: Mapped[str] = mapped_column(Text)
    # File name of the .txt without extension; makes the ingestion idempotent (spec, section 6).
    hash: Mapped[str] = mapped_column(String(128), unique=True)

    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="diario", cascade="all, delete-orphan", order_by="Chunk.ordem"
    )


class Chunk(Base):
    """A slice of a gazette's text, with its full-text vector and its embedding."""

    __tablename__ = "chunks"
    __table_args__ = (
        # Re-ingesting a gazette must not create a second chunk 0.
        UniqueConstraint("diario_id", "ordem"),
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    # UUID because the API exposes it as `trecho_id` (contracts/openapi.yaml).
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    diario_id: Mapped[int] = mapped_column(ForeignKey("diarios.id", ondelete="CASCADE"))
    ordem: Mapped[int] = mapped_column(Integer)
    texto: Mapped[str] = mapped_column(Text)
    # Maintained by Postgres: never written from Python. 'portuguese' gives stemming and stop words.
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('portuguese', texto)", persisted=True)
    )
    embedding: Mapped[Any] = mapped_column(Vector(get_settings().embedding_dim))

    diario: Mapped["Diario"] = relationship(back_populates="chunks")


class Licitacao(Base):
    """A procurement notice extracted by the LLM from a chunk (spec, section 6, item 6)."""

    __tablename__ = "licitacoes"
    __table_args__ = (
        Index("ix_licitacoes_cidade_ibge_data", "cidade_ibge", "data"),
        Index("ix_licitacoes_valor", "valor"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    chunk_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chunks.id", ondelete="CASCADE"))
    diario_id: Mapped[int] = mapped_column(ForeignKey("diarios.id", ondelete="CASCADE"))
    # Copied from the gazette so that the filters of the agent tools need no join.
    cidade_ibge: Mapped[str] = mapped_column(String(7))
    data: Mapped[date] = mapped_column(Date)
    # What the text does not say stays null; the extraction prompt forbids estimating values.
    modalidade: Mapped[str | None] = mapped_column(Text)
    numero: Mapped[str | None] = mapped_column(Text)
    objeto: Mapped[str | None] = mapped_column(Text)
    valor: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))


class ApiClient(Base):
    """A caller of the API (web, postman, evals). Only the SHA-256 of its key is stored."""

    __tablename__ = "api_clients"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    nome: Mapped[str] = mapped_column(String(64), unique=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Conversa(Base):
    __tablename__ = "conversas"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    api_client_id: Mapped[int] = mapped_column(ForeignKey("api_clients.id"))
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    api_client: Mapped["ApiClient"] = relationship()
    mensagens: Mapped[list["Mensagem"]] = relationship(
        back_populates="conversa", cascade="all, delete-orphan", order_by="Mensagem.criada_em"
    )


class Mensagem(Base):
    __tablename__ = "mensagens"
    __table_args__ = (
        # Allowed values come from the Mensagem schema in contracts/openapi.yaml.
        CheckConstraint("papel IN ('usuario', 'assistente')", name="papel"),
        CheckConstraint("feedback IN ('positivo', 'negativo')", name="feedback"),
        # Loads the last N messages of a conversation as context for the agent.
        Index("ix_mensagens_conversa_id_criada_em", "conversa_id", "criada_em"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=func.gen_random_uuid(),
    )
    conversa_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversas.id", ondelete="CASCADE"))
    papel: Mapped[str] = mapped_column(String(16))
    conteudo: Mapped[str] = mapped_column(Text)
    # List of citations as returned by the API: [{"n", "trecho_id", "cidade", "data", "url_pdf"}].
    citacoes: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    feedback: Mapped[str | None] = mapped_column(String(16))
    # Optional free text sent with the feedback. The 500-character limit is enforced by the API
    # (contracts/openapi.yaml), not by the database.
    feedback_comentario: Mapped[str | None] = mapped_column(Text)
    uso_tokens: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    criada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    conversa: Mapped["Conversa"] = relationship(back_populates="mensagens")
