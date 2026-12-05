"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Hard-coded on purpose: a migration describes the schema as it was when it was written, so it
# must not follow a later change of Settings.embedding_dim. Changing the embedding model means a
# new migration (and a re-embedding of every chunk). Keep in sync with app.config (default 768).
EMBEDDING_DIM = 768


def upgrade() -> None:
    # Needs a role allowed to create extensions (superuser, or a trusted extension on managed
    # Postgres). IF NOT EXISTS keeps it safe when a DBA has already installed it.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "api_clients",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("nome", sa.String(length=64), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_api_clients")),
        sa.UniqueConstraint("key_hash", name=op.f("uq_api_clients_key_hash")),
        sa.UniqueConstraint("nome", name=op.f("uq_api_clients_nome")),
    )

    op.create_table(
        "diarios",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("cidade_ibge", sa.String(length=7), nullable=False),
        sa.Column("data", sa.Date(), nullable=False),
        sa.Column("edicao", sa.String(length=32), nullable=True),
        sa.Column("edicao_extra", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("url_pdf", sa.Text(), nullable=False),
        sa.Column("url_txt", sa.Text(), nullable=False),
        sa.Column("hash", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_diarios")),
        sa.UniqueConstraint("hash", name=op.f("uq_diarios_hash")),
    )

    op.create_table(
        "chunks",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("diario_id", sa.Integer(), nullable=False),
        sa.Column("ordem", sa.Integer(), nullable=False),
        sa.Column("texto", sa.Text(), nullable=False),
        sa.Column(
            "tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('portuguese', texto)", persisted=True),
            nullable=False,
        ),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
        sa.ForeignKeyConstraint(
            ["diario_id"],
            ["diarios.id"],
            name=op.f("fk_chunks_diario_id_diarios"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chunks")),
        sa.UniqueConstraint("diario_id", "ordem", name=op.f("uq_chunks_diario_id_ordem")),
    )
    # Full-text search (keyword leg of the hybrid search).
    op.create_index("ix_chunks_tsv", "chunks", ["tsv"], postgresql_using="gin")
    # Semantic search (vector leg). Cosine distance, the metric the embedding model is tuned for.
    op.create_index(
        "ix_chunks_embedding",
        "chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )

    op.create_table(
        "licitacoes",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("chunk_id", sa.UUID(), nullable=False),
        sa.Column("diario_id", sa.Integer(), nullable=False),
        sa.Column("cidade_ibge", sa.String(length=7), nullable=False),
        sa.Column("data", sa.Date(), nullable=False),
        sa.Column("modalidade", sa.Text(), nullable=True),
        sa.Column("numero", sa.Text(), nullable=True),
        sa.Column("objeto", sa.Text(), nullable=True),
        sa.Column("valor", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["chunks.id"],
            name=op.f("fk_licitacoes_chunk_id_chunks"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["diario_id"],
            ["diarios.id"],
            name=op.f("fk_licitacoes_diario_id_diarios"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_licitacoes")),
    )
    op.create_index("ix_licitacoes_cidade_ibge_data", "licitacoes", ["cidade_ibge", "data"])
    op.create_index("ix_licitacoes_valor", "licitacoes", ["valor"])

    op.create_table(
        "conversas",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("api_client_id", sa.Integer(), nullable=False),
        sa.Column(
            "criada_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["api_client_id"],
            ["api_clients.id"],
            name=op.f("fk_conversas_api_client_id_api_clients"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversas")),
    )

    op.create_table(
        "mensagens",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("conversa_id", sa.UUID(), nullable=False),
        sa.Column("papel", sa.String(length=16), nullable=False),
        sa.Column("conteudo", sa.Text(), nullable=False),
        sa.Column(
            "citacoes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("feedback", sa.String(length=16), nullable=True),
        sa.Column("feedback_comentario", sa.Text(), nullable=True),
        sa.Column("uso_tokens", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "criada_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("papel IN ('usuario', 'assistente')", name=op.f("ck_mensagens_papel")),
        sa.CheckConstraint(
            "feedback IN ('positivo', 'negativo')", name=op.f("ck_mensagens_feedback")
        ),
        sa.ForeignKeyConstraint(
            ["conversa_id"],
            ["conversas.id"],
            name=op.f("fk_mensagens_conversa_id_conversas"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mensagens")),
    )
    op.create_index("ix_mensagens_conversa_id_criada_em", "mensagens", ["conversa_id", "criada_em"])


def downgrade() -> None:
    # Dropping a table drops its indexes. Children go before parents because of the foreign keys.
    op.drop_table("mensagens")
    op.drop_table("conversas")
    op.drop_table("licitacoes")
    op.drop_table("chunks")
    op.drop_table("diarios")
    op.drop_table("api_clients")
    # The `vector` extension is deliberately kept: it belongs to the database, not to this
    # schema, and may have been installed by a DBA for other uses.
