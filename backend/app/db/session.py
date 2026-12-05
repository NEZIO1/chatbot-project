from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

# create_engine is lazy: no connection is opened until the first query.
# pool_pre_ping drops connections that went stale (e.g. Cloud SQL restarts) instead of failing.
engine = create_engine(get_settings().database_url, pool_pre_ping=True)

# expire_on_commit=False: objects stay readable after commit, which the API handlers rely on
# when they build the response from the rows they just saved.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one Session per request, always closed at the end."""
    with SessionLocal() as session:
        yield session
