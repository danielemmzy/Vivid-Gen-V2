"""Test-only verification for the Prisma-owned `auth` schema.

A database built from Alembic alone contains only the backend's `core` schema,
but the backend reads credit balances and `emailVerified` from `auth."user"`
(see ``app/repository/credits.py`` and ``app/dependencies.py``). Prisma owns
that schema and its migrations live in ``frontend/prisma/migrations``. The
isolated acceptance runtime applies them with the dedicated non-superuser
migration role before the API/worker/tests start; the runtime application role
deliberately has no DDL privileges, so tests only verify the migrated table is
present instead of attempting schema/table creation.

Test databases only; this never runs against a real environment.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def ensure_auth_schema(connection: AsyncConnection) -> None:
    """Verify the migrated `auth."user"` table exists without runtime DDL."""
    table = (
        await connection.execute(text("""SELECT to_regclass('auth."user"')"""))
    ).scalar_one()
    if table is None:
        raise RuntimeError(
            "The Prisma-owned auth schema is not migrated; apply "
            "`prisma migrate deploy` with the isolated migration authority before tests"
        )
