from datetime import date

import pytest
from pydantic import SecretStr, ValidationError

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


def test_vertex_settings_defaults_and_providers_off_without_a_project(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("GCP_PROJECT_ID", raising=False)

    settings = Settings(_env_file=None)

    assert settings.gcp_project_id is None  # no project: the fakes are used
    assert settings.llm_model == "gemini-3.1-flash-lite"
    assert settings.llm_location == "global"
    assert settings.llm_thinking_level == "MINIMAL"
    assert settings.embedding_model == "gemini-embedding-001"
    assert settings.embedding_location == "us-central1"
    assert settings.embedding_concorrencia == 8


def test_gcp_project_id_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GCP_PROJECT_ID", "meu-projeto")

    assert Settings(_env_file=None).gcp_project_id == "meu-projeto"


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


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_gcp_project_id_means_no_project(monkeypatch: pytest.MonkeyPatch, blank: str):
    # A blank variable (an empty line in .env, an empty value in a deploy) must not look like a
    # configured project, or the real providers would be built with an empty project name.
    monkeypatch.setenv("GCP_PROJECT_ID", blank)

    assert Settings(_env_file=None).gcp_project_id is None


# --- Gemini API key ----------------------------------------------------------------------------


def test_the_gemini_api_key_is_off_by_default(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    settings = Settings(_env_file=None)

    assert settings.gemini_api_key is None
    assert settings.real_providers_enabled is False


def test_the_gemini_api_key_comes_from_the_environment_as_a_secret(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-de-teste")

    settings = Settings(_env_file=None)

    assert isinstance(settings.gemini_api_key, SecretStr)
    assert settings.gemini_api_key.get_secret_value() == "chave-de-teste"
    assert settings.real_providers_enabled is True


def test_the_gemini_api_key_never_shows_in_repr_or_str(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GEMINI_API_KEY", "chave-de-teste")

    settings = Settings(_env_file=None)

    assert "chave-de-teste" not in repr(settings)
    assert "chave-de-teste" not in str(settings)
    assert "chave-de-teste" not in repr(settings.model_dump())


@pytest.mark.parametrize("blank", ["", "   ", "\n"])
def test_a_blank_gemini_api_key_means_no_key(monkeypatch: pytest.MonkeyPatch, blank: str):
    # Same reason as the blank project: an empty variable must not look like a configured key.
    monkeypatch.setenv("GEMINI_API_KEY", blank)

    settings = Settings(_env_file=None)

    assert settings.gemini_api_key is None
    assert settings.real_providers_enabled is False


def test_the_whitespace_around_the_gemini_api_key_is_dropped(monkeypatch: pytest.MonkeyPatch):
    # A secret created with `echo` carries a trailing newline, which would break the header.
    monkeypatch.setenv("GEMINI_API_KEY", "chave-de-teste\n")

    assert Settings(_env_file=None).gemini_api_key.get_secret_value() == "chave-de-teste"


def test_a_google_project_alone_also_enables_the_real_providers(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GCP_PROJECT_ID", "meu-projeto")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    assert Settings(_env_file=None).real_providers_enabled is True
