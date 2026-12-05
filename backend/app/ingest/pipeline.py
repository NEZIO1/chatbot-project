"""Ingestion pipeline: collect, download, clean, chunk, embed, store, extract licitacoes.

Spec, section 6. The last step is optional: without an LLM client the gazette is stored as before.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Chunk, Diario, Licitacao
from app.ingest.chunking import chunk_text
from app.ingest.cleaning import clean_text
from app.ingest.embeddings import Embedder
from app.ingest.extraction import Modalidade, extract_licitacoes, is_candidate, licitacao_key
from app.ingest.querido_diario import Gazette, QueridoDiarioClient, QueridoDiarioError
from app.llm.base import LLMClient

logger = logging.getLogger(__name__)

# Texts per call to the embedder. Real providers cap the batch size; one gazette has ~150 chunks.
EMBED_BATCH_SIZE = 64

# edicao is a short column (String(32)); the API sends plain numbers, this is just a safety net.
_EDICAO_MAX_LEN = 32


@dataclass(frozen=True)
class IngestReport:
    """Counters of one ingestion run."""

    novos: int = 0  # gazettes stored
    pulados: int = 0  # gazettes ignored: already stored (same hash) or without text
    chunks: int = 0  # chunks stored
    cidades_com_falha: tuple[str, ...] = ()  # IBGE codes of the cities that stopped on an error
    licitacoes: int = 0  # licitacoes extracted and stored

    def __add__(self, other: "IngestReport") -> "IngestReport":
        return IngestReport(
            novos=self.novos + other.novos,
            pulados=self.pulados + other.pulados,
            chunks=self.chunks + other.chunks,
            cidades_com_falha=self.cidades_com_falha + other.cidades_com_falha,
            licitacoes=self.licitacoes + other.licitacoes,
        )


def run_ingest(
    session: Session,
    client: QueridoDiarioClient,
    embedder: Embedder,
    cidades: Sequence[str],
    desde: date,
    llm: LLMClient | None = None,
) -> IngestReport:
    """Store every gazette of `cidades` published since `desde` that is not stored yet.

    Idempotent: the natural key of a gazette is its `hash`, so a second run over the same period
    finds every gazette already stored and writes nothing (it does not even download the text).
    Each gazette is saved in its own transaction, together with its chunks and embeddings and, when
    an `llm` is given, the licitacoes extracted from its candidate chunks. Without an `llm`
    nothing is extracted, and a gazette stored that way is not revisited by later runs (they skip
    it by hash), so the caller is expected to warn about it.

    A city whose Querido Diario requests keep failing (after the client's retries) is logged with
    its IBGE code and left in `IngestReport.cidades_com_falha`, and the next city goes on. What was
    saved before the failure stays saved and the failed gazette leaves no trace. Gazettes come
    oldest first, so what is stored is always a contiguous prefix of the period. Any other error
    (embedding service, LLM provider, database) is not specific to a city and propagates; the
    gazette in progress is rolled back whole.
    """
    report = IngestReport()
    for cidade in cidades:
        try:
            for gazette in client.iter_gazettes(cidade, desde):
                report += _ingest_gazette(session, client, embedder, gazette, llm)
        except QueridoDiarioError as exc:
            logger.error("City %s failed, going on with the next one: %s", cidade, exc)
            report += IngestReport(cidades_com_falha=(cidade,))
    logger.info(
        "Ingestion finished: %d new, %d skipped, %d chunks, %d licitacoes, %d failed cities",
        report.novos,
        report.pulados,
        report.chunks,
        report.licitacoes,
        len(report.cidades_com_falha),
    )
    return report


def next_ingest_start(
    session: Session, cidade_ibge: str, default: date, janela_releitura_dias: int
) -> date:
    """First day an incremental run asks for: `janela_releitura_dias` before the last stored one.

    A gazette can reach the Querido Diario after newer ones. Real case: the Contagem gazette dated
    2026-11-26 was scraped on 2026-12-02, after the one dated 2026-11-27 (scraped on 2026-11-29).
    Starting right after the last stored date would never pick it up. Re-reading a few days costs
    only a listing request, since gazettes already stored are skipped by hash before any text is
    downloaded. Never earlier than `default`, which is also the start for a city with no gazette.
    """
    last = session.scalar(select(func.max(Diario.data)).where(Diario.cidade_ibge == cidade_ibge))
    if last is None:
        return default
    return max(default, last - timedelta(days=janela_releitura_dias))


def run_incremental(
    session: Session,
    client: QueridoDiarioClient,
    embedder: Embedder,
    cidades: Sequence[str],
    default_desde: date,
    janela_releitura_dias: int,
    llm: LLMClient | None = None,
) -> IngestReport:
    """`ingest run`: each city restarts a few days before its own last stored gazette."""
    report = IngestReport()
    for cidade in cidades:
        desde = next_ingest_start(session, cidade, default_desde, janela_releitura_dias)
        logger.info("City %s: ingesting since %s", cidade, desde)
        report += run_ingest(session, client, embedder, [cidade], desde, llm)
    return report


def _ingest_gazette(
    session: Session,
    client: QueridoDiarioClient,
    embedder: Embedder,
    gazette: Gazette,
    llm: LLMClient | None,
) -> IngestReport:
    hash_ = gazette.hash
    if hash_ is None:
        logger.warning(
            "Skipping gazette without txt_url: city %s, date %s", gazette.territory_id, gazette.date
        )
        return IngestReport(pulados=1)
    if session.scalar(select(Diario.id).where(Diario.hash == hash_)) is not None:
        return IngestReport(pulados=1)

    texts = chunk_text(clean_text(client.fetch_text(gazette)))
    if not texts:
        logger.warning("Gazette %s has no text after cleaning, storing it without chunks", hash_)
    vectors = _embed(embedder, texts)

    diario = Diario(
        cidade_ibge=gazette.territory_id,
        data=gazette.date,
        edicao=gazette.edition[:_EDICAO_MAX_LEN] if gazette.edition else None,
        edicao_extra=bool(gazette.is_extra_edition),
        url_pdf=gazette.url_pdf,
        url_txt=gazette.txt_url,
        hash=hash_,
        chunks=[
            Chunk(ordem=ordem, texto=texto, embedding=vector)
            for ordem, (texto, vector) in enumerate(zip(texts, vectors, strict=True))
        ],
    )
    try:
        session.add(diario)
        session.flush()  # writes the gazette and its chunks, which gives the licitacoes their ids
        licitacoes = _extract_licitacoes(session, diario, llm) if llm is not None else 0
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info(
        "Stored gazette %s (city %s, %s): %d chunks, %d licitacoes",
        hash_,
        gazette.territory_id,
        gazette.date,
        len(texts),
        licitacoes,
    )
    return IngestReport(novos=1, chunks=len(texts), licitacoes=licitacoes)


def _extract_licitacoes(session: Session, diario: Diario, llm: LLMClient) -> int:
    """Add the licitacoes found in the candidate chunks of `diario`; returns how many.

    Runs inside the gazette's transaction, so the gazette, its chunks and its licitacoes are stored
    together or not at all. Only candidate chunks reach the LLM. A chunk whose answer stays invalid
    after the retry is logged by `extract_licitacoes` and simply adds nothing.

    Chunks overlap, so the same notice can come back from two neighbouring chunks. Within the
    gazette, the first occurrence of each (modalidade, numero) is kept; items without a numero are
    always kept (see `licitacao_key`).
    """
    seen: set[tuple[Modalidade, str]] = set()
    stored = 0
    for chunk in diario.chunks:
        if not is_candidate(chunk.texto):
            continue
        for item in extract_licitacoes(llm, chunk.texto, chunk_id=chunk.id):
            key = licitacao_key(item)
            if key is not None:
                if key in seen:
                    continue
                seen.add(key)
            session.add(
                Licitacao(
                    chunk_id=chunk.id,
                    diario_id=diario.id,
                    cidade_ibge=diario.cidade_ibge,
                    data=diario.data,
                    modalidade=item.modalidade.value,
                    numero=item.numero,
                    objeto=item.objeto,
                    valor=item.valor,
                )
            )
            stored += 1
    return stored


def _embed(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        vectors.extend(embedder.embed(texts[start : start + EMBED_BATCH_SIZE]))
    if len(vectors) != len(texts):
        raise ValueError(f"Embedder returned {len(vectors)} vectors for {len(texts)} texts")
    return vectors
