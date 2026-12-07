"""Shared fixtures.

Database tests run against a dedicated database (`chatbot_test`) on the Postgres started by
`docker compose up -d` (see docker-compose.yml). The database is recreated and migrated once per
pytest session, and every test gets a Session inside a transaction that is rolled back at the end.
SQLite is not an option: pgvector and Portuguese full-text search only exist on Postgres.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]

TEST_DB_NAME = "chatbot_test"
# Same value as backend/.env.example: the Postgres from docker-compose.yml.
LOCAL_DEFAULT_URL = "postgresql+psycopg://chatbot:chatbot@localhost:5433/chatbot"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _render(url: URL) -> str:
    return url.render_as_string(hide_password=False)


# The server comes from DATABASE_URL (CI exports it, port 5432) or from the local compose default.
# Only the database name is swapped: the tests never touch the `chatbot` database itself.
_SERVER_URL = make_url(os.environ.get("DATABASE_URL", LOCAL_DEFAULT_URL))
_TEST_URL = _SERVER_URL.set(database=TEST_DB_NAME)
_ADMIN_URL = _SERVER_URL.set(database="postgres")
TEST_DATABASE_URL = _render(_TEST_URL)

# Set at import time on purpose: `app.db.session` builds its engine from the settings when it is
# imported, which happens while pytest collects the test modules (before any fixture runs).
os.environ["DATABASE_URL"] = TEST_DATABASE_URL


@pytest.fixture(autouse=True)
def _test_settings(monkeypatch: pytest.MonkeyPatch):
    """Give every test an explicit DATABASE_URL and a fresh Settings cache.

    `database_url` has no default on purpose, so the tests must provide one. It points at the test
    database, never at the development one.
    """
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    # No Google project by default, so no test reaches a real provider by accident, whatever the
    # shell or a local .env says. A blank value counts as "not set" (see Settings).
    monkeypatch.setenv("GCP_PROJECT_ID", "")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return TEST_DATABASE_URL


def _create_test_database() -> None:
    """Drop and recreate the test database, so every session starts from a clean schema."""
    if _SERVER_URL.host not in LOCAL_HOSTS:
        pytest.fail(
            f"Refusing to create '{TEST_DB_NAME}' on non-local host {_SERVER_URL.host!r}. "
            "Database tests only run against the local docker compose Postgres.",
            pytrace=False,
        )
    # CREATE/DROP DATABASE cannot run inside a transaction, hence AUTOCOMMIT.
    admin_engine = create_engine(_render(_ADMIN_URL), isolation_level="AUTOCOMMIT")
    unreachable: str | None = None
    try:
        with admin_engine.connect() as conn:
            # FORCE kicks out leftover connections from an interrupted previous run.
            conn.execute(text(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{TEST_DB_NAME}"'))
    except OperationalError as exc:
        unreachable = str(exc.orig)
    finally:
        admin_engine.dispose()
    if unreachable is not None:  # raised outside the except block to avoid a noisy chained trace
        pytest.fail(
            f"Postgres is not reachable at {_SERVER_URL.host}:{_SERVER_URL.port}. "
            "Start it with `docker compose up -d --wait` from backend/ and run the tests again.\n"
            f"Original error: {unreachable}",
            pytrace=False,
        )


def _run_migrations() -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    # Keep pytest's logging setup: alembic's env.py would otherwise reconfigure the root logger.
    config.attributes["configure_logging"] = False
    get_settings.cache_clear()  # migrations/env.py reads the URL from get_settings()
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def db_engine() -> Iterator[Engine]:
    """Engine bound to a freshly migrated test database (created once per session)."""
    _create_test_database()
    _run_migrations()
    engine = create_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()  # the database is kept after the run, to inspect it if a test failed


@pytest.fixture
def db_session(db_engine: Engine) -> Iterator[Session]:
    """Session inside an outer transaction that is rolled back after the test.

    `create_savepoint` turns session.commit() into a RELEASE SAVEPOINT, so code under test can
    commit freely and nothing survives the test.
    """
    connection = db_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


class FakeClock:
    """Manual monotonic clock: tests move time with `advance`, so they never sleep."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def seed(db_session: Session):
    """Seeds gazettes, chunks and licitacoes for the search and agent-tool tests."""
    # Imported here: it pulls in app.db.models, which needs DATABASE_URL, set above at import time.
    from tests.busca_seed import Semeador

    return Semeador(db_session)
