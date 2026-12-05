from datetime import date
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, read from environment variables (and a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # No default on purpose: the app must fail fast if the database is not configured.
    database_url: str
    # Small pool on purpose: Cloud SQL db-f1-micro defaults to max_connections = 25, and Postgres
    # keeps 3 of those for superusers (docs.cloud.google.com/sql/docs/postgres/flags). Worst case
    # is 2 Cloud Run instances plus the `migrate` and `ingest` jobs, each with a full pool:
    # 4 * (3 + 2) = 20.
    db_pool_size: int = 3
    db_max_overflow: int = 2

    querido_diario_base_url: str = "https://api.queridodiario.org.br"
    # IBGE codes: Contagem (3118601) and Betim (3106705).
    cidades_ibge: list[str] = ["3118601", "3106705"]
    ingest_desde: date = date(2026, 9, 1)
    # `ingest run` re-reads this many days before the last stored gazette of each city, because
    # the source sometimes publishes a gazette late (see app/ingest/pipeline.py).
    ingest_janela_releitura_dias: int = 7
    embedding_dim: int = 768

    rate_limit_por_minuto: int = 10
    max_caracteres_pergunta: int = 1000
    mensagens_contexto: int = 6
    agente_max_rodadas: int = 5
    timeout_pergunta_s: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
