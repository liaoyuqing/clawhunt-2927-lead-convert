"""Runtime configuration.

All configuration is read from environment variables. No DSN, credential or
customer identifier is ever hard-coded, per the platform-wide convention.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Immutable view of the process environment used by this service."""

    database_url: str
    echo_sql: bool = False


def load_settings() -> Settings:
    """Build settings from the environment.

    Raises:
        RuntimeError: when required configuration is missing. The service
        never falls back to a built-in default host or password.
    """

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is required (SQLAlchemy URL for PostgreSQL 16, "
            "for example postgresql+psycopg://<user>:<password>@<host>:<port>/<db>)"
        )
    return Settings(database_url=url, echo_sql=os.environ.get("SQL_ECHO") == "1")
