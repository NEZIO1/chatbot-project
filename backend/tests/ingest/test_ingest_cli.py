from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import func, select
from typer.testing import CliRunner

from app.config import get_settings
from app.db.models import Diario, Licitacao
from app.ingest import cli
from app.ingest.chunking import chunk_text
from app.ingest.cleaning import clean_text
from app.ingest.cli import ingest_app
from app.ingest.extraction import is_candidate
from app.llm.fake import FakeLLMClient

runner = CliRunner()


@pytest.fixture
def wired_cli(monkeypatch, db_session, gazette_api):
    """Point the CLI at the test database session and at the recorded API."""

    @contextmanager
    def open_session():
        yield db_session

    monkeypatch.setattr(cli, "_open_session", open_session)
    monkeypatch.setattr(cli, "_build_client", lambda settings: gazette_api.client())
    return gazette_api


def stored_count(session) -> int:
    return session.scalar(select(func.count()).select_from(Diario))


# --- guard: fake providers are refused outside dev ---------------------------------------------


@pytest.mark.parametrize(
    "args", [["run"], ["backfill", "--desde", "2026-11-25"]], ids=["run", "backfill"]
)
def test_without_dev_the_commands_refuse_to_run_and_write_nothing(wired_cli, db_session, args):
    result = runner.invoke(ingest_app, args)

    assert result.exit_code == 1
    assert "--dev" in result.output
    assert "embeddings falsos" in result.output
    assert stored_count(db_session) == 0
    # It fails before the first request: no listing, no download.
    assert wired_cli.requests == []


def test_without_dev_the_guard_comes_before_the_fake_provider_warnings(wired_cli):
    result = runner.invoke(ingest_app, ["run"])

    assert "FakeEmbedder" not in result.output
    assert "PULADA" not in result.output


def test_with_dev_the_commands_keep_the_warnings_and_store_the_gazettes(wired_cli, db_session):
    result = runner.invoke(ingest_app, ["backfill", "--dev", "--desde", "2026-11-25"])

    assert result.exit_code == 0, result.output
    assert "FakeEmbedder" in result.output
    assert "PULADA" in result.output
    assert stored_count(db_session) == 4


def test_backfill_ingests_and_warns_about_fake_embeddings(wired_cli, db_session):
    result = runner.invoke(ingest_app, ["backfill", "--dev", "--desde", "2026-11-25"])

    assert result.exit_code == 0, result.output
    assert "FakeEmbedder" in result.output
    assert "4 novos" in result.output
    assert stored_count(db_session) == 4


def test_backfill_second_run_stores_nothing(wired_cli, db_session):
    runner.invoke(ingest_app, ["backfill", "--dev", "--desde", "2026-11-25"])

    result = runner.invoke(ingest_app, ["backfill", "--dev", "--desde", "2026-11-25"])

    assert result.exit_code == 0, result.output
    assert "0 novos" in result.output
    assert "4 pulados" in result.output
    assert stored_count(db_session) == 4


def test_backfill_requires_a_valid_date(wired_cli):
    assert runner.invoke(ingest_app, ["backfill", "--dev"]).exit_code != 0
    assert runner.invoke(ingest_app, ["backfill", "--dev", "--desde", "25/11/2026"]).exit_code != 0


def test_run_starts_from_the_configured_date_then_re_reads_the_recent_days(
    wired_cli, db_session, monkeypatch
):
    monkeypatch.setenv("INGEST_DESDE", "2026-11-26")
    get_settings.cache_clear()  # settings are cached; make the command see the new value

    first = runner.invoke(ingest_app, ["run", "--dev"])
    second = runner.invoke(ingest_app, ["run", "--dev"])

    assert first.exit_code == 0, first.output
    assert "2 novos" in first.output
    assert second.exit_code == 0, second.output
    # The re-read window brings the 2 stored gazettes back, and they are skipped by hash.
    assert "0 novos, 2 pulados" in second.output
    assert set(db_session.scalars(select(Diario.data))) == {date(2026, 11, 26)}


def test_run_uses_the_window_from_the_settings(wired_cli, db_session, monkeypatch):
    runner.invoke(
        ingest_app, ["backfill", "--dev", "--desde", "2026-11-26"]
    )  # stores 11-26 of both cities
    monkeypatch.setenv("INGEST_DESDE", "2026-11-01")
    monkeypatch.setenv("INGEST_JANELA_RELEITURA_DIAS", "1")  # re-reads from 11-25
    get_settings.cache_clear()

    result = runner.invoke(ingest_app, ["run", "--dev"])

    assert result.exit_code == 0, result.output
    assert "2 novos, 2 pulados" in result.output  # the two gazettes of 11-25 are new


def test_a_failing_city_does_not_stop_the_others_and_the_exit_code_is_1(wired_cli, db_session):
    wired_cli.search_status["3118601"] = 500

    result = runner.invoke(ingest_app, ["backfill", "--dev", "--desde", "2026-11-25"])

    assert result.exit_code == 1
    assert "2 novos" in result.output  # Betim was ingested
    assert "Cidades com falha: 3118601" in result.output  # and only the failed city is named
    assert set(db_session.scalars(select(Diario.cidade_ibge))) == {"3106705"}


def test_run_also_fails_with_exit_code_1_when_a_city_fails(wired_cli, db_session):
    wired_cli.search_status["3106705"] = 503

    result = runner.invoke(ingest_app, ["run", "--dev"])

    assert result.exit_code == 1
    assert "Cidades com falha: 3106705" in result.output
    assert set(db_session.scalars(select(Diario.cidade_ibge))) == {"3118601"}


def test_without_an_llm_client_the_command_warns_once_and_stores_no_licitacoes(
    wired_cli, db_session
):
    result = runner.invoke(ingest_app, ["backfill", "--dev", "--desde", "2026-11-25"])

    assert result.exit_code == 0, result.output
    assert result.output.count("extração de licitações foi PULADA") == 1
    assert "0 licitações" in result.output
    assert db_session.scalar(select(func.count()).select_from(Licitacao)) == 0
    assert stored_count(db_session) == 4  # the gazettes are stored anyway


def test_the_llm_client_goes_to_the_pipeline_and_the_report_counts_licitacoes(
    wired_cli, db_session, monkeypatch, contagem_txt
):
    # --desde 2026-11-26: one Contagem gazette (the real excerpt) and one Betim gazette.
    candidates = sum(
        is_candidate(chunk)
        for text in (contagem_txt, wired_cli.betim_text)
        for chunk in chunk_text(clean_text(text))
    )
    item = '{"modalidade": "pregao", "objeto": "material escolar"}'
    llm = FakeLLMClient(['{"licitacoes": [' + item + "]}"] * candidates)
    monkeypatch.setattr(cli, "_build_llm", lambda settings: llm)

    result = runner.invoke(ingest_app, ["backfill", "--dev", "--desde", "2026-11-26"])

    assert result.exit_code == 0, result.output
    assert "PULADA" not in result.output
    assert f"{candidates} licitações" in result.output
    assert len(llm.calls) == candidates
    assert db_session.scalar(select(func.count()).select_from(Licitacao)) == candidates
