#!/usr/bin/env python3
"""Prove the *effective* migration connection, not just a database name.

Run inside the one-shot `migrate-core` job (same env as `alembic upgrade head`)
so it reads exactly the configuration Alembic will use. Prints a safe identity
(never the password) and exits non-zero when the target is not the authorized
one.

Authorization requires ALL of:
  * MIGRATION_TARGET_ENV matches APP_ENV (no accidental cross-environment run);
  * the effective URL host/database/role equal the declared ones;
  * the effective role is the non-superuser MIGRATE role, never an app role;
  * the server reports the same database/role through a live connection;
  * the role can create objects in the `core` and `auth` schemas (DDL authority);
  * the run instance id matches the server-side marker, so migrations cannot
    silently land in another environment's database.
"""
from __future__ import annotations

import asyncio
import os
import sys
from urllib.parse import urlsplit

from app.core.config import settings  # the same object Alembic reads via env.py


def fail(message: str) -> "NoReturn":  # type: ignore[name-defined]
    print(f"MIGRATION TARGET REFUSED: {message}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    expected_env = os.environ.get("MIGRATION_TARGET_ENV", "")
    expected_db = os.environ.get("POSTGRES_DB", "")
    expected_user = os.environ.get("POSTGRES_MIGRATE_USER", "")
    expected_instance = os.environ.get("MIGRATION_TARGET_INSTANCE_ID", "")

    if not expected_env or not expected_db or not expected_user:
        fail("MIGRATION_TARGET_ENV, POSTGRES_DB and POSTGRES_MIGRATE_USER are required")

    app_env = os.environ.get("APP_ENV", "")
    if app_env != expected_env:
        fail(f"APP_ENV {app_env!r} is not the authorized migration environment {expected_env!r}")

    parts = urlsplit(settings.database_url.replace("postgresql+asyncpg", "postgresql"))
    if parts.path.lstrip("/") != expected_db:
        fail(f"effective database {parts.path.lstrip('/')!r} != authorized {expected_db!r}")
    if parts.username != expected_user:
        fail(f"effective role {parts.username!r} != authorized migrate role {expected_user!r}")
    if parts.hostname not in {"postgres", "127.0.0.1", "localhost"}:
        fail(f"effective host {parts.hostname!r} is not the compose data network")

    async def check_live() -> tuple[str, bool, bool, str]:
        import asyncpg  # type: ignore[import-not-found]

        conn = await asyncpg.connect(settings.database_url.replace("postgresql+asyncpg", "postgresql"))
        try:
            current = await conn.fetchval("SELECT current_database()")
            role = await conn.fetchval("SELECT current_user")
            is_super = await conn.fetchval(
                "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"
            )
            can_ddl = await conn.fetchval(
                "SELECT has_schema_privilege(current_user, 'core', 'CREATE') "
                "AND has_schema_privilege(current_user, 'auth', 'CREATE')"
            )
            marker = None
            try:
                marker = await conn.fetchval(
                    "SELECT instance_id FROM public.migration_target_marker LIMIT 1"
                )
            except Exception:  # table absent in a fresh database
                marker = None
            return f"{current}/{role}", bool(is_super), bool(can_ddl), marker or ""
        finally:
            await conn.close()

    live, is_super, can_ddl, marker = asyncio.run(check_live())
    if live != f"{expected_db}/{expected_user}":
        fail(f"server reports {live!r}, expected {expected_db}/{expected_user}")
    if is_super:
        fail(f"migration role {expected_user!r} must not be a superuser")
    if not can_ddl:
        fail(f"migration role {expected_user!r} lacks DDL authority on core/auth")
    if not expected_instance:
        fail("MIGRATION_TARGET_INSTANCE_ID is required: a target without a run marker cannot be authorised")
    if marker != expected_instance:
        fail(
            "server marker "
            f"{marker!r} does not match MIGRATION_TARGET_INSTANCE_ID {expected_instance!r}"
        )

    print(f"MIGRATION TARGET OK: env={expected_env} instance={expected_instance or 'unset'} database={expected_db} role={expected_user} non_superuser=true")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
