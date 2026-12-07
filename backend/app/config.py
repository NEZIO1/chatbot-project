from datetime import date
from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, read from environment variables (and a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # No default on purpose: the app must fail fast if the database is not configured.
    database_url: str
    # Small pool on purpose: the database is Postgres on a 1 GB e2-micro VM with
    # max_connections = 50 (infra/db/run-postgres.sh), and Postgres keeps 3 of those for
    # superusers. Worst case is 2 Cloud Run instances plus the `migrate` and `ingest` jobs, each
    # with a full pool: 4 * (3 + 2) = 20. The rest is headroom for the backup, an admin psql and
    # a deploy where two revisions overlap.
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

    # Two ways to reach the same Gemini models; with neither set the real providers are off: the
    # ingestion needs `--dev` (fake embeddings, no extraction) and the API answers with the fake
    # agent, so everything runs locally without a Google credential.
    #
    # Gemini Developer API (AI Studio, prepaid), authenticated with an API key. It wins when both
    # are set. This is the path of the deployed project: a Google Cloud free-trial billing account
    # cannot pay for Vertex AI generative calls (spec, section 8). `llm_location` and
    # `embedding_location` mean nothing in this mode.
    gemini_api_key: SecretStr | None = None
    # Google Cloud project that serves the models on Vertex AI (Application Default Credentials).
    gcp_project_id: str | None = None
    # `global` is the multi-region endpoint of the Gemini models, 10% cheaper than a regional one
    # (spec, section 8).
    llm_model: str = "gemini-3.1-flash-lite"
    llm_location: str = "global"
    # How much the model thinks before answering. MINIMAL is the cheapest level and the default of
    # Gemini 3.1 Flash-Lite; it is stated here so a model swap does not change the cost by accident.
    # None leaves the choice to the model. Not every model accepts every level: when changing
    # `llm_model`, check https://docs.cloud.google.com/vertex-ai/generative-ai/docs/thinking
    llm_thinking_level: str | None = "MINIMAL"
    embedding_model: str = "gemini-embedding-001"
    embedding_location: str = "us-central1"
    # gemini-embedding-001 takes one text per request, so a batch is sent as parallel requests.
    embedding_concorrencia: int = 8
    # The project's quota is 50,000 input tokens per minute in us-central1 (Service Usage API). The
    # embedder paces itself 10% below it, so the ingestion does not live on 429 answers.
    embedding_tokens_por_minuto: int = 45_000

    @field_validator("gcp_project_id")
    @classmethod
    def _blank_project_is_none(cls, value: str | None) -> str | None:
        # An empty variable (a blank line in .env, an empty value in a deploy) is "no project".
        return (value or "").strip() or None

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def _blank_key_is_none(cls, value: object) -> object:
        # Same rule as the project. The strip also drops the newline a secret created with `echo`
        # carries, which would make an invalid HTTP header.
        if isinstance(value, str):
            return value.strip() or None
        return value

    @property
    def real_providers_enabled(self) -> bool:
        """True when the real LLM and embedder can be built (an API key or a Google project)."""
        return self.gemini_api_key is not None or self.gcp_project_id is not None

    rate_limit_por_minuto: int = 10
    max_caracteres_pergunta: int = 1000
    mensagens_contexto: int = 6
    agente_max_rodadas: int = 5
    timeout_pergunta_s: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
