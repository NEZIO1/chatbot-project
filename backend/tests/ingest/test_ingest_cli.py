from contextlib import contextmanager
from datetime import date

import pytest
from sqlalchemy import func, select
from typer.testing import CliRunner

from app.config import get_settings
from app.db.models import Diario
from app.ingest import cli
from app.ingest.cli import ingest_app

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


def test_backfill_ingests_and_warns_about_fake_embeddings(wired_cli, db_session):
    result = runner.invoke(ingest_app, ["backfill", "--desde", "2026-11-25"])

    assert result.exit_code == 0, result.output
    assert "FakeEmbedder" in result.output
    assert "4 novos" in result.output
    assert stored_count(db_session) == 4


def test_backfill_second_run_stores_nothing(wired_cli, db_session):
    runner.invoke(ingest_app, ["backfill", "--desde", "2026-11-25"])

    result = runner.invoke(ingest_app, ["backfill", "--desde", "2026-11-25"])

    assert result.exit_code == 0, result.output
    assert "0 novos" in result.output
    assert "4 pulados" in result.output
    assert stored_count(db_session) == 4


def test_backfill_requires_a_valid_date(wired_cli):
    assert runner.invoke(ingest_app, ["backfill"]).exit_code != 0
    assert runner.invoke(ingest_app, ["backfill", "--desde", "25/11/2026"]).exit_code != 0


def test_run_starts_from_the_configured_date_then_re_reads_the_recent_days(
    wired_cli, db_session, monkeypatch
):
    monkeypatch.setenv("INGEST_DESDE", "2026-11-26")
    get_settings.cache_clear()  # settings are cached; make the command see the new value

    first = runner.invoke(ingest_app, ["run"])
    second = runner.invoke(ingest_app, ["run"])

    assert first.exit_code == 0, first.output
    assert "2 novos" in first.output
    assert second.exit_code == 0, second.output
    # The re-read window brings the 2 stored gazettes back, and they are skipped by hash.
    assert "0 novos, 2 pulados" in second.output
    assert set(db_session.scalars(select(Diario.data))) == {date(2026, 11, 26)}


def test_run_uses_the_window_from_the_settings(wired_cli, db_session, monkeypatch):
    runner.invoke(ingest_app, ["backfill", "--desde", "2026-11-26"])  # stores 11-26 of both cities
    monkeypatch.setenv("INGEST_DESDE", "2026-11-01")
    monkeypatch.setenv("INGEST_JANELA_RELEITURA_DIAS", "1")  # re-reads from 11-25
    get_settings.cache_clear()

    result = runner.invoke(ingest_app, ["run"])

    assert result.exit_code == 0, result.output
    assert "2 novos, 2 pulados" in result.output  # the two gazettes of 11-25 are new


def test_a_failing_city_does_not_stop_the_others_and_the_exit_code_is_1(wired_cli, db_session):
    wired_cli.search_status["3118601"] = 500

    result = runner.invoke(ingest_app, ["backfill", "--desde", "2026-11-25"])

    assert result.exit_code == 1
    assert "2 novos" in result.output  # Betim was ingested
    assert "Cidades com falha: 3118601" in result.output  # and only the failed city is named
    assert set(db_session.scalars(select(Diario.cidade_ibge))) == {"3106705"}


def test_run_also_fails_with_exit_code_1_when_a_city_fails(wired_cli, db_session):
    wired_cli.search_status["3106705"] = 503

    result = runner.invoke(ingest_app, ["run"])

    assert result.exit_code == 1
    assert "Cidades com falha: 3106705" in result.output
    assert set(db_session.scalars(select(Diario.cidade_ibge))) == {"3118601"}
