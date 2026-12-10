"""Integration fixtures for PostgreSQL-backed production tests.

These tests intentionally use the project's migrated PostgreSQL schema and
RLS policies. Each test runs inside an outer transaction; service-level
session.commit() calls use savepoints so the fixture can roll the test data
back when the test ends.
"""
from __future__ import annotations

import os
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.testing.isolation import (
    validate_isolated_test_environment,
    verify_isolated_test_docker,
    verify_live_isolated_test_services,
)
from tests.auth_schema import ensure_auth_schema

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL


@pytest_asyncio.fixture(scope="session", autouse=True)
async def isolated_services_verified():
    """Prove the live PostgreSQL and Redis identities before test writes."""
    target = validate_isolated_test_environment()
    try:
        if os.environ.get("VIVIDGEN_TEST_DOCKER_PREFLIGHT") != "host-verified":
            verify_isolated_test_docker(target, require_frontend=False)
        await verify_live_isolated_test_services(target)
    except Exception as exc:
        pytest.fail(f"Could not verify isolated PostgreSQL/Redis identities: {type(exc).__name__}")


def new_id(prefix: str) -> str:
    """Return a unique id that fits the app's VARCHAR(32) identifiers."""
    return f"{prefix[:7]}_{uuid4().hex[:24]}"


@pytest_asyncio.fixture
async def auth_schema(isolated_services_verified):
    """The `auth` schema is owned by Prisma and its migrations live in
    `frontend/`, so a database built only with Alembic has no credit rows to
    read. Provision the columns the backend uses (never dropping or rewriting
    existing data) so these tests can run against a fresh test database."""
    from app.core.database import engine

    async with engine.begin() as connection:
        await ensure_auth_schema(connection)
    yield


@pytest_asyncio.fixture
async def db_session(auth_schema):
    # Import lazily so collection remains possible in environments without
    # the optional PostgreSQL driver; executing these tests requires asyncpg.
    from app.core.database import engine

    async with engine.connect() as connection:
        outer_transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            # Use session-level settings so commits within the service under
            # test do not silently clear the user's RLS context.
            await session.execute(text("SELECT set_config('app.current_user_id', '', false)"))
            await session.execute(text("SELECT set_config('app.is_system_context', 'false', false)"))
            yield session
        finally:
            try:
                await session.rollback()
                await session.close()
            finally:
                if outer_transaction.is_active:
                    await outer_transaction.rollback()
                # set_config(..., false) survives rollback, so explicitly
                # clear session state before returning the pooled connection.
                try:
                    reset_tx = await connection.begin()
                    await connection.execute(text("SELECT set_config('app.current_user_id', '', false)"))
                    await connection.execute(text("SELECT set_config('app.is_system_context', 'false', false)"))
                    await reset_tx.commit()
                except Exception:
                    await connection.rollback()


@pytest.fixture
def as_user():
    async def _as_user(session: AsyncSession, user_id: str) -> None:
        await session.execute(
            text("SELECT set_config('app.current_user_id', :uid, false)"),
            {"uid": user_id},
        )
        await session.execute(text("SELECT set_config('app.is_system_context', 'false', false)"))

    return _as_user
