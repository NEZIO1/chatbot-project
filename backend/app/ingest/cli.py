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
from app.llm.base import LLMClient, LLMError

ingest_app = typer.Typer(
    help="Ingestão dos diários oficiais (Querido Diário) no banco.", no_args_is_help=True
)

FAKE_EMBEDDINGS_WARNING = (
    "AVISO: usando FakeEmbedder. Os embeddings gravados são FALSOS (vetores sem significado), "
    "então a busca semântica não funciona com estes dados. Para usar o embedder real, defina "
    "GEMINI_API_KEY (ou GCP_PROJECT_ID) e rode sem --dev."
)

# With a Gemini API key (GEMINI_API_KEY) or a Google project (GCP_PROJECT_ID) configured the real
# embedder and LLM are used and no flag is needed: that is how the deployed job runs. Without
# either only the fakes exist, and running with them has to be a conscious choice (`--dev`), never
# what a scheduled job does.
FAKE_PROVIDERS_REFUSED = (
    "Erro: nem GEMINI_API_KEY nem GCP_PROJECT_ID estão definidos, então os provedores reais de "
    "embedding e de LLM estão desligados. Rodar assim gravaria embeddings falsos e pularia a "
    "extração de licitações, e os diários gravados assim não são refeitos nas próximas execuções "
    "(são pulados pelo hash). Defina GEMINI_API_KEY (chave do Google AI Studio) ou "
    "GCP_PROJECT_ID (no notebook, com as credenciais de `gcloud auth application-default "
    "login`) ou, para desenvolvimento local, use --dev."
)

DevOption = Annotated[
    bool,
    typer.Option(
        "--dev",
        help=(
            "Força os provedores falsos: embeddings falsos e sem extração de licitações, mesmo "
            "com GEMINI_API_KEY ou GCP_PROJECT_ID definidos. Sem nenhum dos dois, é obrigatório. "
            "Só para dev."
        ),
    ),
]

NO_LLM_WARNING = (
    "AVISO: nenhum cliente LLM configurado, então a extração de licitações foi PULADA: nenhuma "
    "licitação será gravada. Para usar o LLM real, defina GEMINI_API_KEY (ou GCP_PROJECT_ID) e "
    "rode sem --dev. "
    "Diários gravados agora não são reprocessados nas próximas execuções (são pulados pelo "
    "hash), então ficam sem licitações até haver um reprocessamento."
)


@contextmanager
def _open_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def _build_client(settings: Settings) -> QueridoDiarioClient:
    return QueridoDiarioClient(settings.querido_diario_base_url)


def _build_embedder(settings: Settings) -> Embedder:
    if not settings.real_providers_enabled:
        typer.secho(FAKE_EMBEDDINGS_WARNING, fg=typer.colors.YELLOW, err=True)
        return FakeEmbedder(settings.embedding_dim)
    # Imported here so the Google SDK (slow to import) is only loaded by runs that use it.
    from app.llm.vertex_embeddings import VertexEmbedder

    return VertexEmbedder.from_settings(settings)


def _build_llm(settings: Settings) -> LLMClient | None:
    if not settings.real_providers_enabled:
        # Without a client the pipeline skips the extraction.
        typer.secho(NO_LLM_WARNING, fg=typer.colors.YELLOW, err=True)
        return None
    from app.llm.vertex import VertexLLMClient

    return VertexLLMClient.from_settings(settings)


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
    settings = get_settings()
    if dev:
        # --dev forces the fakes: the builders below pick them when no provider is configured.
        settings = settings.model_copy(update={"gcp_project_id": None, "gemini_api_key": None})
    elif not settings.real_providers_enabled:
        # No real provider is configured. Refuse before touching the API or the database: a
        # scheduled job must never write fake embeddings that later runs would not redo.
        typer.secho(FAKE_PROVIDERS_REFUSED, fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one INFO line per request is noise
    try:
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
                report = run_ingest(
                    session, client, embedder, settings.cidades_ibge, desde, llm=llm
                )
    except LLMError as exc:
        # The provider failed after its own retries (or answered something unusable). The gazette
        # in progress was rolled back and the ones before it stay saved. LLM errors never carry
        # the prompt, so the message is safe to print.
        typer.secho(f"Erro no provedor de IA: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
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
