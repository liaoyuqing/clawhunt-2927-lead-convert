"""Engine and session wiring.

The engine is created lazily so that importing the application never performs
I/O; tests and deployments configure the DSN through the DATABASE_URL variable.
"""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import load_settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def configure_engine(url: str, *, echo: bool = False) -> Engine:
    """(Re)bind the process-wide engine to url. Used by startup and tests."""

    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = create_engine(url, echo=echo, pool_pre_ping=True, future=True)
    _session_factory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        settings = load_settings()
        configure_engine(settings.database_url, echo=settings.echo_sql)
    assert _engine is not None
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory


def reset_engine() -> None:
    """Dispose the engine and forget it (used between tests)."""

    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed afterwards."""

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
