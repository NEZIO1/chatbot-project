"""Ingestion pipeline: collect -> download -> clean -> chunk -> embed -> store (spec, section 6)."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Chunk, Diario
from app.ingest.chunking import chunk_text
from app.ingest.cleaning import clean_text
from app.ingest.embeddings import Embedder
from app.ingest.querido_diario import Gazette, QueridoDiarioClient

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

    def __add__(self, other: "IngestReport") -> "IngestReport":
        return IngestReport(
            novos=self.novos + other.novos,
            pulados=self.pulados + other.pulados,
            chunks=self.chunks + other.chunks,
        )


def run_ingest(
    session: Session,
    client: QueridoDiarioClient,
    embedder: Embedder,
    cidades: Sequence[str],
    desde: date,
) -> IngestReport:
    """Store every gazette of `cidades` published since `desde` that is not stored yet.

    Idempotent: the natural key of a gazette is its `hash`, so a second run over the same period
    finds every gazette already stored and writes nothing (it does not even download the text).
    Each gazette is saved in its own transaction, together with its chunks and embeddings. If a
    download or the embedding fails, the error propagates, the gazettes already saved stay saved,
    and the failed one leaves no trace. Gazettes come oldest first, so what is stored is always a
    contiguous prefix of the period and the next run can simply continue from there.
    """
    report = IngestReport()
    for cidade in cidades:
        for gazette in client.iter_gazettes(cidade, desde):
            report += _ingest_gazette(session, client, embedder, gazette)
    logger.info(
        "Ingestion finished: %d new, %d skipped, %d chunks",
        report.novos,
        report.pulados,
        report.chunks,
    )
    return report


def next_ingest_start(session: Session, cidade_ibge: str, default: date) -> date:
    """Day after the latest gazette stored for the city, or `default` if there is none."""
    last = session.scalar(select(func.max(Diario.data)).where(Diario.cidade_ibge == cidade_ibge))
    return default if last is None else last + timedelta(days=1)


def run_incremental(
    session: Session,
    client: QueridoDiarioClient,
    embedder: Embedder,
    cidades: Sequence[str],
    default_desde: date,
) -> IngestReport:
    """`ingest run`: each city continues from where its own last stored gazette stopped."""
    report = IngestReport()
    for cidade in cidades:
        desde = next_ingest_start(session, cidade, default_desde)
        logger.info("City %s: ingesting since %s", cidade, desde)
        report += run_ingest(session, client, embedder, [cidade], desde)
    return report


def _ingest_gazette(
    session: Session, client: QueridoDiarioClient, embedder: Embedder, gazette: Gazette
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
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info(
        "Stored gazette %s (city %s, %s): %d chunks",
        hash_,
        gazette.territory_id,
        gazette.date,
        len(texts),
    )
    return IngestReport(novos=1, chunks=len(texts))


def _embed(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        vectors.extend(embedder.embed(texts[start : start + EMBED_BATCH_SIZE]))
    if len(vectors) != len(texts):
        raise ValueError(f"Embedder returned {len(vectors)} vectors for {len(texts)} texts")
    return vectors
