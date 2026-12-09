"""Test-only provisioning for the Prisma-owned `auth` schema.

A database built from Alembic alone contains only the backend's `core` schema,
but the backend reads credit balances and `emailVerified` from `auth."user"`
(see ``app/repository/credits.py`` and ``app/dependencies.py``). Prisma owns
that schema and its migrations live in ``frontend/prisma/migrations``, so the
backend test suites provision the columns they read rather than depending on
``prisma migrate deploy`` having run against the test database first.

The DDL mirrors the ``User`` model in ``frontend/prisma/schema.prisma`` for the
columns the backend uses. It is idempotent and additive: it never drops or
rewrites an existing table or row. Test databases only; this never runs against
a real environment.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

AUTH_USER_DDL = (
    'CREATE TABLE IF NOT EXISTS auth."user" ('
    "id TEXT PRIMARY KEY,"
    "name TEXT NOT NULL,"
    "email TEXT NOT NULL UNIQUE,"
    '"emailVerified" boolean NOT NULL DEFAULT false,'
    "image TEXT,"
    "credits integer NOT NULL DEFAULT 100,"
    "role text NOT NULL DEFAULT 'user',"
    '"createdAt" timestamptz NOT NULL DEFAULT now(),'
    '"updatedAt" timestamptz NOT NULL DEFAULT now())'
)


async def ensure_auth_schema(connection: AsyncConnection) -> None:
    """Create the `auth` schema and the minimal `auth."user"` table if absent."""
    await connection.execute(text("CREATE SCHEMA IF NOT EXISTS auth"))
    await connection.execute(text(AUTH_USER_DDL))
