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
from app.llm.base import LLMClient

ingest_app = typer.Typer(
    help="Ingestão dos diários oficiais (Querido Diário) no banco.", no_args_is_help=True
)

FAKE_EMBEDDINGS_WARNING = (
    "AVISO: usando FakeEmbedder. Os embeddings gravados são FALSOS (vetores sem significado), "
    "então a busca semântica não funciona com estes dados. O embedder real chega na tarefa A1."
)

# Task A1 plugs in the real Vertex embedder and LLM. Once they are configured, the guard below
# (and the `--dev` flag) goes away: a deployed job then runs without any flag.
FAKE_PROVIDERS_REFUSED = (
    "Erro: os provedores reais de embedding e de LLM ainda não estão configurados (chegam na "
    "tarefa A1). Rodar agora gravaria embeddings falsos e pularia a extração de licitações, e os "
    "diários gravados assim não são refeitos nas próximas execuções (são pulados pelo hash). "
    "Para desenvolvimento local, use --dev."
)

DevOption = Annotated[
    bool,
    typer.Option(
        "--dev",
        help="Permite rodar com embeddings falsos e sem extração de licitações. Só para dev.",
    ),
]

NO_LLM_WARNING = (
    "AVISO: nenhum cliente LLM configurado, então a extração de licitações foi PULADA: nenhuma "
    "licitação será gravada. O cliente real chega na tarefa A1. Diários gravados agora não são "
    "reprocessados nas próximas execuções (são pulados pelo hash), então ficam sem licitações "
    "até haver um reprocessamento."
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


def _build_llm(settings: Settings) -> LLMClient | None:
    # No real provider until task A1: without a client the pipeline skips the extraction. Replace
    # this with the real adapter when A1 lands; nothing else in this module changes.
    typer.secho(NO_LLM_WARNING, fg=typer.colors.YELLOW, err=True)
    return None


@ingest_app.command("run")
def run(dev: DevOption = False) -> None:
    """Ingestão incremental: cada cidade recomeça alguns dias antes do último diário gravado."""
    _execute(None, dev)


@ingest_app.command("backfill")
def backfill(
    desde: Annotated[
        datetime,
        typer.Option(
            formats=["%Y-%m-%d"],
            help="Data inicial de publicação (AAAA-MM-DD). Diários já gravados são pulados.",
        ),
    ],
    dev: DevOption = False,
) -> None:
    """Ingere todos os diários publicados desde uma data. Pode ser repetido sem duplicar nada."""
    _execute(desde.date(), dev)


def _execute(desde: date | None, dev: bool) -> None:
    """Run the pipeline. `desde=None` means incremental (see `run_incremental`)."""
    if not dev:
        # Only fake providers exist for now. Refuse before touching the API or the database: a
        # scheduled job must never write fake embeddings that later runs would not redo.
        typer.secho(FAKE_PROVIDERS_REFUSED, fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one INFO line per request is noise
    settings = get_settings()
    embedder = _build_embedder(settings)
    llm = _build_llm(settings)
    with _open_session() as session, _build_client(settings) as client:
        if desde is None:
            report = run_incremental(
                session,
                client,
                embedder,
                settings.cidades_ibge,
                settings.ingest_desde,
                settings.ingest_janela_releitura_dias,
                llm=llm,
            )
        else:
            report = run_ingest(session, client, embedder, settings.cidades_ibge, desde, llm=llm)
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
        f"{report.chunks} chunks, {report.licitacoes} licitações."
    )
