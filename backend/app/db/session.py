from collections.abc import Iterator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings


def make_engine(settings: Settings) -> Engine:
    """Build the engine; the pool limits come from Settings (see the budget in app/config.py)."""
    return create_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        # Drops connections that went stale (e.g. the database VM restarts) instead of failing.
        pool_pre_ping=True,
    )


# create_engine is lazy: no connection is opened until the first query.
engine = make_engine(get_settings())

# expire_on_commit=False: objects stay readable after commit, which the API handlers rely on
# when they build the response from the rows they just saved.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one Session per request, always closed at the end."""
    with SessionLocal() as session:
        yield session
