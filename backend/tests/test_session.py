from app.config import Settings
from app.db.session import engine, make_engine


def test_engine_pool_follows_the_settings():
    settings = Settings(_env_file=None, db_pool_size=2, db_max_overflow=1)

    custom = make_engine(settings)

    try:
        assert custom.pool.size() == 2
        # No public accessor for the overflow limit; the attribute is what QueuePool reads.
        assert custom.pool._max_overflow == 1
        assert custom.pool._pre_ping is True
    finally:
        custom.dispose()


def test_module_engine_uses_the_default_pool_settings():
    defaults = Settings(_env_file=None)

    assert engine.pool.size() == defaults.db_pool_size
    assert engine.pool._max_overflow == defaults.db_max_overflow
    assert engine.pool._pre_ping is True
