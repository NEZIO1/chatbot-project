import pytest

from app.config import get_settings


@pytest.fixture(autouse=True)
def _test_settings(monkeypatch: pytest.MonkeyPatch):
    """Give every test an explicit DATABASE_URL and a fresh Settings cache.

    `database_url` has no default on purpose, so the tests must provide one.
    """
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test:test@localhost:5432/test")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
