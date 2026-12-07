"""The queries behind the agent tools: hybrid search over the chunks.

Every statement is built with SQLAlchemy and bound parameters. What the model sends (a question, a
city, dates) only ever travels as a parameter, and every column, operator and sort order in the SQL
is written here. The model never writes SQL.

Hybrid search (spec, section 7) runs two searches over the same filters and fuses the rankings:

- full-text: the words of the question, stemmed by the Portuguese configuration, against
  `chunks.tsv`. Good at names, numbers and exact terms;
- vector: cosine distance between the embedding of the question and `chunks.embedding`. Good at
  meaning and at questions typed without accents.

Known limitation of the full-text leg: the `portuguese` configuration does not strip accents, so
"licitacao" does not match "licitação" there. The vector leg covers that case.
"""

import uuid
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import (
    ColumnElement,
    Select,
    Text,
    cast,
    func,
    literal,
    literal_column,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.orm import Session

from app.db.models import Chunk, Diario, Licitacao

# Candidates each search gives to the fusion, and chunks the fusion hands back (spec, section 7).
CANDIDATOS_POR_BUSCA = 20
TRECHOS_POR_RESPOSTA = 8
# Constant of Reciprocal Rank Fusion. 60 is the value of the original paper; it keeps a first
# place from outweighing agreement between the two rankings.
RRF_K = 60

# A constant of ours, never user input: the same configuration that builds `chunks.tsv`.
_CONFIG_PORTUGUES = literal_column("'portuguese'::regconfig")


@dataclass(frozen=True)
class Trecho:
    """A chunk with the data of its gazette: what a tool shows and what a citation points to."""

    id: uuid.UUID
    ordem: int
    texto: str
    cidade_ibge: str
    data: date
    url_pdf: str


def fundir_rrf[T: (int, str, uuid.UUID)](
    rankings: Sequence[Sequence[T]], k: int = RRF_K
) -> list[tuple[T, float]]:
    """Reciprocal Rank Fusion: merge several rankings of the same kind of item into one.

    Each ranking gives an item `1 / (k + position)`, position counting from 1, and an item's score
    is the sum over the rankings it appears in. An item that two searches both like beats one that
    only one of them put first, without comparing their scores (which are on different scales).

    Returns `(item, score)`, best first. Equal scores are ordered by the item itself, so the result
    never depends on the order of the rankings or on the hash seed. An item repeated inside one
    ranking counts once (its first position).
    """
    pontos: dict[T, float] = {}
    for ranking in rankings:
        vistos: set[Hashable] = set()
        for posicao, item in enumerate(ranking, start=1):
            if item in vistos:
                continue
            vistos.add(item)
            pontos[item] = pontos.get(item, 0.0) + 1.0 / (k + posicao)
    return sorted(pontos.items(), key=lambda par: (-par[1], par[0]))


def _filtros_diario(
    cidade_ibge: str | None, desde: date | None, ate: date | None
) -> list[ColumnElement[bool]]:
    """Filters on the gazette of a chunk. Both dates are inclusive."""
    filtros: list[ColumnElement[bool]] = []
    if cidade_ibge is not None:
        filtros.append(Diario.cidade_ibge == cidade_ibge)
    if desde is not None:
        filtros.append(Diario.data >= desde)
    if ate is not None:
        filtros.append(Diario.data <= ate)
    return filtros


def buscar_fulltext(
    session: Session,
    consulta: str,
    *,
    cidade_ibge: str | None = None,
    desde: date | None = None,
    ate: date | None = None,
    limite: int = CANDIDATOS_POR_BUSCA,
) -> list[uuid.UUID]:
    """Ids of the chunks that share a word with the question, best first.

    A question is natural language ("licitações de pavimentação em novembro"), and requiring every
    word (`plainto_tsquery`, `websearch_to_tsquery`) often finds nothing. So the stemmed words are
    joined with OR: a chunk needs only one of them to be a candidate. The ranking then favours
    the chunks that match more of them:

    1. how many distinct words of the question the chunk has. `ts_rank_cd` alone does not do this:
       with OR it rewards repetition, and a chunk that repeats one word outranks a chunk that has
       three of them;
    2. `ts_rank_cd` (cover density), to order chunks that match the same words;
    3. the id, so equal ranks give the same answer every time.

    A question made only of noise words ("de a o") has no searchable word and returns nothing.
    """
    pergunta = literal(consulta, Text)
    # plainto_tsquery stems and drops noise words and ignores operators in the text (& | ! <->), so
    # its output is a safe list of quoted lexemes joined by " & ". Swapping the operator makes OR.
    tsquery = cast(
        func.replace(cast(func.plainto_tsquery(_CONFIG_PORTUGUES, pergunta), Text), " & ", " | "),
        TSQUERY,
    )
    # The lexemes of the question, stemmed the same way as the query above.
    palavras = func.tsvector_to_array(func.to_tsvector(_CONFIG_PORTUGUES, pergunta))
    # Distinct words of the question present in the chunk: the lexemes of the chunk minus the
    # lexemes left after deleting the words of the question.
    casadas = func.length(Chunk.tsv) - func.length(func.ts_delete(Chunk.tsv, palavras))

    stmt = (
        select(Chunk.id)
        .join(Diario, Diario.id == Chunk.diario_id)
        .where(
            Chunk.tsv.op("@@", is_comparison=True)(tsquery),
            *_filtros_diario(cidade_ibge, desde, ate),
        )
        .order_by(casadas.desc(), func.ts_rank_cd(Chunk.tsv, tsquery).desc(), Chunk.id)
        .limit(limite)
    )
    return list(session.scalars(stmt))


def buscar_vetorial(
    session: Session,
    vetor: Sequence[float],
    *,
    cidade_ibge: str | None = None,
    desde: date | None = None,
    ate: date | None = None,
    limite: int = CANDIDATOS_POR_BUSCA,
) -> list[uuid.UUID]:
    """Ids of the chunks closest to `vetor` (the embedding of the question), nearest first.

    Cosine distance, the metric of the HNSW index (`vector_cosine_ops`). It always returns
    `limite` chunks if the filters leave that many: there is no minimum similarity.

    With a filter, the HNSW index alone is not enough: it reads the nearest neighbours first
    (`hnsw.ef_search`, 40 by default) and the filter runs after, so a selective filter (a city, a
    week) can leave fewer than `limite`, even none. `hnsw.iterative_scan = relaxed_order` makes the
    index keep reading until the filter is satisfied. `SET LOCAL` limits the setting to the current
    transaction, so it cannot leak into another request that reuses the pooled connection. It
    needs a transaction: the session is never in autocommit, so SQLAlchemy already opened one.
    """
    filtros = _filtros_diario(cidade_ibge, desde, ate)
    distancia = Chunk.embedding.cosine_distance(list(vetor))

    stmt: Select = select(Chunk.id, distancia.label("distancia"))
    if filtros:
        session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        stmt = stmt.join(Diario, Diario.id == Chunk.diario_id).where(*filtros)
    # No second sort key in SQL: it would stop Postgres from using the index for the ordering.
    stmt = stmt.order_by(distancia).limit(limite)

    linhas = session.execute(stmt).all()
    # `relaxed_order` may return neighbours slightly out of order, and equal distances need a
    # fixed order: sort the few rows here (distance, then id).
    linhas.sort(key=lambda linha: (linha.distancia, linha.id))
    return [linha.id for linha in linhas]


def carregar_trechos(session: Session, ids: Sequence[uuid.UUID]) -> list[Trecho]:
    """The chunks with those ids, in the same order. An id that does not exist is skipped."""
    if not ids:
        return []
    linhas = session.execute(
        select(Chunk.id, Chunk.ordem, Chunk.texto, Diario.cidade_ibge, Diario.data, Diario.url_pdf)
        .join(Diario, Diario.id == Chunk.diario_id)
        .where(Chunk.id.in_(list(ids)))
    ).all()
    por_id = {linha.id: Trecho(*linha) for linha in linhas}
    return [por_id[i] for i in ids if i in por_id]


def buscar_hibrido(
    session: Session,
    consulta: str,
    vetor: Sequence[float],
    *,
    cidade_ibge: str | None = None,
    desde: date | None = None,
    ate: date | None = None,
    limite: int = TRECHOS_POR_RESPOSTA,
) -> list[Trecho]:
    """The `limite` best chunks for a question: both searches, fused with RRF, best first."""
    filtros = {"cidade_ibge": cidade_ibge, "desde": desde, "ate": ate}
    textual = buscar_fulltext(session, consulta, limite=CANDIDATOS_POR_BUSCA, **filtros)
    semantica = buscar_vetorial(session, vetor, limite=CANDIDATOS_POR_BUSCA, **filtros)
    fundidos = fundir_rrf([textual, semantica])
    return carregar_trechos(session, [id_ for id_, _ in fundidos[:limite]])


@dataclass(frozen=True)
class TrechoComVizinhos:
    """A chunk and the chunks right before and after it in the same gazette (None at the edges)."""

    anterior: Trecho | None
    trecho: Trecho
    proximo: Trecho | None


def buscar_trecho_com_vizinhos(session: Session, trecho_id: uuid.UUID) -> TrechoComVizinhos | None:
    """The chunk with that id and its neighbours (`ordem` one before and one after), or None.

    A chunk is cut at a fixed size, so a sentence, a table or a notice often continues in the next
    chunk. Reading the neighbours is how the agent checks what a chunk leaves out.
    """
    alvo = select(Chunk.diario_id, Chunk.ordem).where(Chunk.id == trecho_id).subquery()
    linhas = session.execute(
        select(Chunk.id, Chunk.ordem, Chunk.texto, Diario.cidade_ibge, Diario.data, Diario.url_pdf)
        .join(Diario, Diario.id == Chunk.diario_id)
        .join(
            alvo,
            (Chunk.diario_id == alvo.c.diario_id)
            & Chunk.ordem.between(alvo.c.ordem - 1, alvo.c.ordem + 1),
        )
        .order_by(Chunk.ordem)
    ).all()
    trechos = [Trecho(*linha) for linha in linhas]
    centro = next((t for t in trechos if t.id == trecho_id), None)
    if centro is None:
        return None
    return TrechoComVizinhos(
        anterior=next((t for t in trechos if t.ordem == centro.ordem - 1), None),
        trecho=centro,
        proximo=next((t for t in trechos if t.ordem == centro.ordem + 1), None),
    )


# Sort orders of `consultar_licitacoes`. The key comes from the model, the clause from here: the
# text the model sends is only ever used to look a clause up, never put in the SQL. Value sorts
# leave the rows without a value last (an unknown value is neither the biggest nor the smallest).
# The last key is the id, so a tie always gives the same order.
ORDENACOES_LICITACOES: dict[str, tuple[ColumnElement, ...]] = {
    "data_desc": (Licitacao.data.desc(), Licitacao.id.desc()),
    "data_asc": (Licitacao.data.asc(), Licitacao.id.asc()),
    "valor_desc": (Licitacao.valor.desc().nulls_last(), Licitacao.data.desc(), Licitacao.id.desc()),
    "valor_asc": (Licitacao.valor.asc().nulls_last(), Licitacao.data.desc(), Licitacao.id.desc()),
}


@dataclass(frozen=True)
class LicitacaoEncontrada:
    """A licitacao and the chunk it was extracted from (the source a citation points to)."""

    chunk_id: uuid.UUID
    cidade_ibge: str
    data: date
    url_pdf: str
    modalidade: str | None
    numero: str | None
    objeto: str | None
    valor: Decimal | None


@dataclass(frozen=True)
class ResumoLicitacoes:
    """Totals over every licitacao that passes the filter, not only over the rows returned.

    The sums, the biggest and the smallest value ignore the licitacoes without a value: they are
    None when `com_valor` is 0. `total` counts all of them.
    """

    total: int
    com_valor: int
    soma_valor: Decimal | None
    maior_valor: Decimal | None
    menor_valor: Decimal | None


def consultar_licitacoes(
    session: Session,
    *,
    cidade_ibge: str | None = None,
    modalidade: str | None = None,
    desde: date | None = None,
    ate: date | None = None,
    texto_objeto: str | None = None,
    ordenar_por: str = "data_desc",
    limite: int = 10,
) -> tuple[list[LicitacaoEncontrada], ResumoLicitacoes]:
    """The licitacoes that pass the filters (up to `limite`, in the order asked) and their summary.

    `ordenar_por` must be a key of `ORDENACOES_LICITACOES` (KeyError otherwise: the tool validates
    it before). `texto_objeto` is full-text over `objeto` in Portuguese and, unlike the chunk
    search, requires every word of it (AND): it is a filter, and a loose match would inflate the
    summary a question about totals relies on. A text of noise words only matches nothing.
    There is no index on `to_tsvector(objeto)`: the table is small (one row per notice extracted).
    """
    ordem = ORDENACOES_LICITACOES[ordenar_por]
    filtros: list[ColumnElement[bool]] = []
    if cidade_ibge is not None:
        filtros.append(Licitacao.cidade_ibge == cidade_ibge)
    if modalidade is not None:
        filtros.append(Licitacao.modalidade == modalidade)
    if desde is not None:
        filtros.append(Licitacao.data >= desde)
    if ate is not None:
        filtros.append(Licitacao.data <= ate)
    if texto_objeto is not None:
        filtros.append(
            func.to_tsvector(_CONFIG_PORTUGUES, Licitacao.objeto).op("@@", is_comparison=True)(
                func.plainto_tsquery(_CONFIG_PORTUGUES, literal(texto_objeto, Text))
            )
        )

    linhas = session.execute(
        select(
            Licitacao.chunk_id,
            Licitacao.cidade_ibge,
            # The date of the gazette, the one a citation shows: the same as Licitacao.data.
            Diario.data,
            Diario.url_pdf,
            Licitacao.modalidade,
            Licitacao.numero,
            Licitacao.objeto,
            Licitacao.valor,
        )
        .join(Diario, Diario.id == Licitacao.diario_id)
        .where(*filtros)
        .order_by(*ordem)
        .limit(limite)
    ).all()

    total, com_valor, soma, maior, menor = session.execute(
        select(
            func.count(),
            func.count(Licitacao.valor),
            func.sum(Licitacao.valor),
            func.max(Licitacao.valor),
            func.min(Licitacao.valor),
        ).where(*filtros)
    ).one()
    return (
        [LicitacaoEncontrada(*linha) for linha in linhas],
        ResumoLicitacoes(
            total=total, com_valor=com_valor, soma_valor=soma, maior_valor=maior, menor_valor=menor
        ),
    )
