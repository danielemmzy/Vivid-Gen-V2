#!/usr/bin/env bash
# Grant the API runtime role the minimum access it needs on the auth schema.
#
# FastAPI owns `core`, but a few backend paths read/write the credit balance and
# email-verification flag on `auth."user"` (repository/credits.py, routers/account.py,
# dependencies.py, webhooks/fal.py). Instead of giving the app role blanket DML on
# the whole auth schema, grant column-level privileges on that one table only, as
# the PostgreSQL ADMIN role, after `migrate-auth` has created it. Idempotent.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"

set -a
# shellcheck source=/dev/null
. "$RUNTIME_ENV"
set +a

: "${POSTGRES_ADMIN_USER:?POSTGRES_ADMIN_USER is required}"
: "${POSTGRES_APP_USER:?POSTGRES_APP_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"

docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_ADMIN_USER" -d "$POSTGRES_DB" \
  -v app_user="$POSTGRES_APP_USER" <<'SQL'
DO $$
BEGIN
  IF to_regclass('auth."user"') IS NULL THEN
    RAISE EXCEPTION 'auth."user" is missing; the Prisma auth migration has not run';
  END IF;
END
$$;
GRANT USAGE ON SCHEMA auth TO :"app_user";
GRANT SELECT (id, credits, "emailVerified") ON auth."user" TO :"app_user";
GRANT UPDATE (credits) ON auth."user" TO :"app_user";
SQL

echo "RUNTIME AUTH ACCESS OK: $POSTGRES_APP_USER may SELECT/UPDATE credits on auth.\"user\" only"
