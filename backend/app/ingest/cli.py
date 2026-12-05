"""`ingest` commands: `run` (incremental) and `backfill --desde AAAA-MM-DD`.

This module only defines `ingest_app`. It is attached to the root CLI in `app/cli.py` with
`app.add_typer(ingest_app, name="ingest")`.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated

import typer
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.session import SessionLocal
from app.ingest.embeddings import Embedder, FakeEmbedder
from app.ingest.pipeline import IngestReport, run_incremental, run_ingest
from app.ingest.querido_diario import QueridoDiarioClient

ingest_app = typer.Typer(
    help="Ingestão dos diários oficiais (Querido Diário) no banco.", no_args_is_help=True
)

FAKE_EMBEDDINGS_WARNING = (
    "AVISO: usando FakeEmbedder. Os embeddings gravados são FALSOS (vetores sem significado), "
    "então a busca semântica não funciona com estes dados. O embedder real chega na tarefa A1."
)


@contextmanager
def _open_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def _build_client(settings: Settings) -> QueridoDiarioClient:
    return QueridoDiarioClient(settings.querido_diario_base_url)


def _build_embedder(settings: Settings) -> Embedder:
    # Replace with the real embedder when task A1 lands; nothing else in this module changes.
    typer.secho(FAKE_EMBEDDINGS_WARNING, fg=typer.colors.YELLOW, err=True)
    return FakeEmbedder(settings.embedding_dim)


@ingest_app.command("run")
def run() -> None:
    """Ingestão incremental: cada cidade recomeça alguns dias antes do último diário gravado."""
    _execute(None)


@ingest_app.command("backfill")
def backfill(
    desde: Annotated[
        datetime,
        typer.Option(
            formats=["%Y-%m-%d"],
            help="Data inicial de publicação (AAAA-MM-DD). Diários já gravados são pulados.",
        ),
    ],
) -> None:
    """Ingere todos os diários publicados desde uma data. Pode ser repetido sem duplicar nada."""
    _execute(desde.date())


def _execute(desde: date | None) -> None:
    """Run the pipeline. `desde=None` means incremental (see `run_incremental`)."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one INFO line per request is noise
    settings = get_settings()
    embedder = _build_embedder(settings)
    with _open_session() as session, _build_client(settings) as client:
        if desde is None:
            report = run_incremental(
                session,
                client,
                embedder,
                settings.cidades_ibge,
                settings.ingest_desde,
                settings.ingest_janela_releitura_dias,
            )
        else:
            report = run_ingest(session, client, embedder, settings.cidades_ibge, desde)
    _print_report(report)
    if report.cidades_com_falha:
        # Gazettes saved before the failure stay saved; the next run picks up from there. The exit
        # code is what marks the Cloud Run job as failed.
        typer.secho(
            f"Cidades com falha: {', '.join(report.cidades_com_falha)} (detalhes no log).",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(1)


def _print_report(report: IngestReport) -> None:
    typer.echo(
        f"Ingestão concluída: {report.novos} novos, {report.pulados} pulados, "
        f"{report.chunks} chunks."
    )
