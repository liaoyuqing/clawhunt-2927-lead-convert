"""Test harness: a real PostgreSQL 16 database created from the Alembic migration.

TEST_DATABASE_URL must point at a PostgreSQL 16 server and a database that the
test user may connect to for administration (for example the default postgres
database). The suite creates, migrates, truncates and reuses the database named
by TEST_DB_NAME (default: clawhunt_2927_test). No SQLite fallback exists on
purpose: transaction and locking behaviour must be exercised on the real engine.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]

_ADMIN_URL_RAW = os.environ.get("TEST_DATABASE_URL")
if not _ADMIN_URL_RAW:
    raise RuntimeError(
        "TEST_DATABASE_URL is required. Point it at a PostgreSQL 16 server, e.g. "
        "postgresql+psycopg://<user>:<password>@<host>:<port>/postgres"
    )

TEST_DB_NAME = os.environ.get("TEST_DB_NAME", "clawhunt_2927_test")
ADMIN_URL = make_url(_ADMIN_URL_RAW)
TEST_URL = ADMIN_URL.set(database=TEST_DB_NAME)

# Imported modules read DATABASE_URL lazily, so the test DSN wins.
os.environ["DATABASE_URL"] = str(TEST_URL)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import configure_engine, get_engine, get_session_factory, reset_engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> Iterator[None]:
    """Drop and recreate the test database, then run alembic upgrade head."""

    admin_engine = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT", future=True)
    with admin_engine.connect() as connection:
        connection.execute(text('DROP DATABASE IF EXISTS "{0}" WITH (FORCE)'.format(TEST_DB_NAME)))
        connection.execute(text('CREATE DATABASE "{0}"'.format(TEST_DB_NAME)))
    admin_engine.dispose()

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", str(TEST_URL))
    command.upgrade(config, "head")

    reset_engine()
    configure_engine(str(TEST_URL))
    yield
    reset_engine()


@pytest.fixture(autouse=True)
def clean_tables(migrated_database: None) -> Iterator[None]:
    """Start every test from an empty schema."""

    with get_engine().begin() as connection:
        connection.execute(
            text(
                "TRUNCATE crm_change_log, crm_interaction, crm_opportunity, "
                "crm_lead, crm_contact, crm_company RESTART IDENTITY CASCADE"
            )
        )
    yield


@pytest.fixture
def org_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def owner_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def raw_client() -> Iterator[TestClient]:
    """Client that surfaces 500 responses instead of re-raising (rollback test)."""

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def db_session() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
