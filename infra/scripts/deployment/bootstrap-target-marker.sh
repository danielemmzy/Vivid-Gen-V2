#!/usr/bin/env bash
# Create/refresh the migration target marker as the PostgreSQL ADMIN role.
#
# The marker is the positive identity that verify-migration-target.py and
# verify-prisma-target.mjs require before any migration runs. Only the admin
# role may write it; the migrate role is granted SELECT so the verifier can
# read it, and no runtime role can change it.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
MIGRATION_TARGET_INSTANCE_ID="${MIGRATION_TARGET_INSTANCE_ID:?MIGRATION_TARGET_INSTANCE_ID is required}"
EXPECTED_ENV="${EXPECTED_ENV:-production}"

set -a
# shellcheck source=/dev/null
. "$RUNTIME_ENV"
set +a

: "${POSTGRES_ADMIN_USER:?POSTGRES_ADMIN_USER is required}"
: "${POSTGRES_MIGRATE_USER:?POSTGRES_MIGRATE_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"

docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_ADMIN_USER" -d "$POSTGRES_DB" \
  -v instance="$MIGRATION_TARGET_INSTANCE_ID" \
  -v target_env="$EXPECTED_ENV" \
  -v migrate_user="$POSTGRES_MIGRATE_USER" <<'SQL'
CREATE TABLE IF NOT EXISTS public.migration_target_marker (
  instance_id text NOT NULL,
  target_env text NOT NULL
);
DELETE FROM public.migration_target_marker;
INSERT INTO public.migration_target_marker (instance_id, target_env)
VALUES (:'instance', :'target_env');
GRANT USAGE ON SCHEMA public TO :"migrate_user";
GRANT SELECT ON public.migration_target_marker TO :"migrate_user";
SQL

echo "MIGRATION TARGET MARKER OK: env=$EXPECTED_ENV instance=$MIGRATION_TARGET_INSTANCE_ID"
