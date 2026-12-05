from datetime import date
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import (
    ApiClient,
    Base,
    Chunk,
    Conversa,
    Diario,
    Licitacao,
    Mensagem,
)
from app.db.session import get_session

EMBEDDING_DIM = 768


def make_vector(position: int) -> list[float]:
    """Unit vector with a single 1.0, so cosine distance between two of them is 0 or 1."""
    vector = [0.0] * EMBEDDING_DIM
    vector[position] = 1.0
    return vector


def make_diario(hash_: str = "hash-0001", **overrides) -> Diario:
    values = {
        "cidade_ibge": "3118601",
        "data": date(2026, 10, 14),
        "edicao": "3921",
        "edicao_extra": False,
        "url_pdf": f"https://data.queridodiario.ok.org.br/3118601/2026-10-14/{hash_}.pdf",
        "url_txt": f"https://data.queridodiario.ok.org.br/3118601/2026-10-14/{hash_}.txt",
        "hash": hash_,
    }
    values.update(overrides)
    return Diario(**values)


def test_diario_with_two_chunks_is_found_by_portuguese_full_text_search(db_session: Session):
    diario = make_diario()
    diario.chunks = [
        Chunk(
            ordem=0,
            texto="A prefeitura abriu a licitação para compra de merenda escolar.",
            embedding=make_vector(0),
        ),
        Chunk(
            ordem=1,
            texto="O decreto nomeia servidores aprovados no concurso público.",
            embedding=make_vector(1),
        ),
    ]
    db_session.add(diario)
    db_session.flush()

    # The plural in the query matches the singular in the text only if the 'portuguese'
    # configuration stems both words to the same root.
    query = (
        select(Chunk)
        .where(Chunk.tsv.bool_op("@@")(func.plainto_tsquery("portuguese", "licitações")))
        .order_by(Chunk.ordem)
    )
    found = db_session.scalars(query).all()

    assert [chunk.ordem for chunk in found] == [0]
    assert found[0].diario_id == diario.id


def test_chunk_tsv_follows_the_text_when_it_is_updated(db_session: Session):
    diario = make_diario()
    chunk = Chunk(ordem=0, texto="Pregão eletrônico", embedding=make_vector(0))
    diario.chunks = [chunk]
    db_session.add(diario)
    db_session.flush()

    chunk.texto = "Concorrência pública"
    db_session.flush()  # the generated column is recomputed by Postgres, not by Python

    def count_matches(word: str) -> int:
        query = (
            select(func.count())
            .select_from(Chunk)
            .where(Chunk.tsv.bool_op("@@")(func.plainto_tsquery("portuguese", word)))
        )
        return db_session.scalar(query)

    assert count_matches("pregão") == 0
    assert count_matches("concorrência") == 1


def test_diario_hash_is_unique(db_session: Session):
    db_session.add(make_diario("same-hash"))
    db_session.flush()

    db_session.add(make_diario("same-hash", data=date(2026, 10, 15)))
    with pytest.raises(IntegrityError, match="diarios"):
        db_session.flush()


def test_chunk_order_is_unique_within_a_diario(db_session: Session):
    diario = make_diario()
    diario.chunks = [
        Chunk(ordem=0, texto="primeiro", embedding=make_vector(0)),
        Chunk(ordem=0, texto="duplicado", embedding=make_vector(1)),
    ]
    db_session.add(diario)

    with pytest.raises(IntegrityError, match="chunks"):
        db_session.flush()


def test_nearest_chunk_by_cosine_distance(db_session: Session):
    diario = make_diario()
    diario.chunks = [
        Chunk(ordem=0, texto="longe", embedding=make_vector(0)),
        Chunk(ordem=1, texto="perto", embedding=make_vector(1)),
    ]
    db_session.add(diario)
    db_session.flush()

    nearest = db_session.scalars(
        select(Chunk).order_by(Chunk.embedding.cosine_distance(make_vector(1))).limit(1)
    ).one()

    assert nearest.texto == "perto"


def test_licitacao_value_can_be_null_and_keeps_decimals(db_session: Session):
    diario = make_diario()
    chunk = Chunk(ordem=0, texto="Pregão 12/2026", embedding=make_vector(0))
    diario.chunks = [chunk]
    db_session.add(diario)
    db_session.flush()

    sem_valor = Licitacao(
        chunk_id=chunk.id,
        diario_id=diario.id,
        cidade_ibge=diario.cidade_ibge,
        data=diario.data,
        modalidade="pregão eletrônico",
        numero="12/2026",
        objeto="Merenda escolar",
        valor=None,
    )
    com_valor = Licitacao(
        chunk_id=chunk.id,
        diario_id=diario.id,
        cidade_ibge=diario.cidade_ibge,
        data=diario.data,
        valor=Decimal("1234567.89"),
    )
    db_session.add_all([sem_valor, com_valor])
    db_session.flush()
    db_session.expire_all()

    assert sem_valor.valor is None
    assert com_valor.valor == Decimal("1234567.89")
    assert com_valor.modalidade is None  # fields absent from the text stay null


def test_conversation_flow_applies_defaults(db_session: Session):
    client = ApiClient(nome="postman", key_hash="a" * 64)
    conversa = Conversa(api_client=client)
    pergunta = Mensagem(conversa=conversa, papel="usuario", conteudo="Quais licitações abriram?")
    resposta = Mensagem(
        conversa=conversa,
        papel="assistente",
        conteudo="Há um pregão [1].",
        citacoes=[{"n": 1, "trecho_id": "7f1c2a9e-1b2d-4c3e-9f00-1a2b3c4d5e6f"}],
        uso_tokens={"tokens_entrada": 10, "tokens_saida": 5},
    )
    db_session.add_all([client, conversa, pergunta, resposta])
    db_session.flush()
    db_session.expire_all()

    assert client.ativo is True
    assert client.criado_em is not None
    assert conversa.id is not None
    assert conversa.criada_em is not None
    assert pergunta.citacoes == []
    assert pergunta.feedback is None
    assert pergunta.feedback_comentario is None
    assert pergunta.uso_tokens is None
    assert resposta.citacoes[0]["n"] == 1
    assert resposta.uso_tokens == {"tokens_entrada": 10, "tokens_saida": 5}


def test_mensagem_stores_feedback_with_an_optional_comment(db_session: Session):
    conversa = Conversa(api_client=ApiClient(nome="web", key_hash="a" * 64))
    sem_comentario = Mensagem(
        conversa=conversa, papel="assistente", conteudo="Resposta A.", feedback="positivo"
    )
    com_comentario = Mensagem(
        conversa=conversa,
        papel="assistente",
        conteudo="Resposta B.",
        feedback="negativo",
        feedback_comentario="Citou o diário errado.",
    )
    db_session.add_all([sem_comentario, com_comentario])
    db_session.flush()
    db_session.expire_all()

    assert sem_comentario.feedback_comentario is None
    assert com_comentario.feedback == "negativo"
    assert com_comentario.feedback_comentario == "Citou o diário errado."


def test_api_client_name_is_unique(db_session: Session):
    db_session.add(ApiClient(nome="web", key_hash="a" * 64))
    db_session.flush()

    db_session.add(ApiClient(nome="web", key_hash="b" * 64))
    with pytest.raises(IntegrityError, match="api_clients"):
        db_session.flush()


@pytest.mark.parametrize(
    ("column", "value"),
    [("papel", "sistema"), ("feedback", "neutro")],
)
def test_mensagem_rejects_values_outside_the_contract(db_session: Session, column: str, value: str):
    conversa = Conversa(api_client=ApiClient(nome="web", key_hash="a" * 64))
    values = {"papel": "assistente", "conteudo": "texto", "feedback": None}
    values[column] = value
    db_session.add(Mensagem(conversa=conversa, **values))

    with pytest.raises(IntegrityError, match="mensagens"):
        db_session.flush()


def test_schema_has_vector_extension_and_embedding_dimension(db_session: Session):
    extension = db_session.scalar(text("SELECT extname FROM pg_extension WHERE extname = 'vector'"))
    embedding_type = db_session.scalar(
        text(
            "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
            "WHERE a.attrelid = 'chunks'::regclass AND a.attname = 'embedding'"
        )
    )
    tsv_generated = db_session.scalar(
        text(
            "SELECT a.attgenerated FROM pg_attribute a "
            "WHERE a.attrelid = 'chunks'::regclass AND a.attname = 'tsv'"
        )
    )

    assert extension == "vector"
    assert embedding_type == f"vector({get_settings().embedding_dim})"
    assert tsv_generated == "s"  # 's' = STORED generated column


def test_schema_has_the_indexes_from_the_spec(db_session: Session):
    rows = db_session.execute(
        text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
    ).all()
    definitions = {name: definition for name, definition in rows}

    def only(table: str, *needles: str) -> str:
        matches = [
            d
            for d in definitions.values()
            if f" ON public.{table} " in d and all(n in d for n in needles)
        ]
        assert len(matches) == 1, f"expected exactly one index on {table} with {needles}"
        return matches[0]

    only("chunks", "USING gin", "(tsv)")
    only("chunks", "USING hnsw", "(embedding vector_cosine_ops)")
    only("licitacoes", "USING btree", "(cidade_ibge, data)")
    only("licitacoes", "USING btree", "(valor)")
    only("diarios", "UNIQUE", "(hash)")


def test_models_and_migrations_describe_the_same_schema(db_engine: Engine):
    """Guards against editing models.py without writing the matching migration."""
    with db_engine.connect() as connection:
        context = MigrationContext.configure(connection)
        diff = compare_metadata(context, Base.metadata)

    assert diff == []


def test_get_session_yields_a_working_session_and_closes_it(db_engine: Engine):
    generator = get_session()
    session = next(generator)

    assert session.execute(text("SELECT 1")).scalar_one() == 1

    with pytest.raises(StopIteration):
        next(generator)
    assert not session.in_transaction()  # closed by the dependency, connection back to the pool
