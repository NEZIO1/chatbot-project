from datetime import date

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings


def test_settings_defaults(test_database_url: str):
    settings = Settings(_env_file=None)

    assert settings.database_url == test_database_url
    assert settings.querido_diario_base_url == "https://api.queridodiario.org.br"
    assert settings.cidades_ibge == ["3118601", "3106705"]
    assert settings.ingest_desde == date(2026, 9, 1)
    assert settings.ingest_janela_releitura_dias == 7
    assert settings.embedding_dim == 768
    assert settings.rate_limit_por_minuto == 10
    assert settings.max_caracteres_pergunta == 1000
    assert settings.mensagens_contexto == 6
    assert settings.agente_max_rodadas == 5
    assert settings.timeout_pergunta_s == 60
    assert settings.db_pool_size == 3
    assert settings.db_max_overflow == 2


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DATABASE_URL")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_get_settings_is_cached():
    assert get_settings() is get_settings()


def test_default_pool_fits_the_database_connection_budget():
    # The database VM runs Postgres with max_connections = 50 (3 are reserved for superusers).
    # The worst case is 2 Cloud Run instances plus the `migrate` and `ingest` jobs, each with
    # a full pool. Half the budget is kept free for the backup, an admin psql and overlapping
    # revisions. See the comment on Settings.db_pool_size.
    settings = Settings(_env_file=None)
    per_process = settings.db_pool_size + settings.db_max_overflow

    assert 4 * per_process <= (50 - 3) // 2
