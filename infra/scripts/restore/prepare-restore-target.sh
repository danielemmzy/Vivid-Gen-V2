#!/usr/bin/env bash
# Prepare a DISPOSABLE restore database with this run's marker.
#
# Runs as the PostgreSQL admin role. Creates the target database owned by the
# migrate role, refuses to touch a database that already holds application
# tables, and writes public.restore_target_marker(instance_id, target_env) so
# verify-restore-target.sh can prove the target is the authorised, empty one.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
TARGET_DB="${TARGET_DB:?TARGET_DB is required}"
RESTORE_INSTANCE_ID="${RESTORE_INSTANCE_ID:?RESTORE_INSTANCE_ID is required}"
RESTORE_TARGET_ENV="${RESTORE_TARGET_ENV:?RESTORE_TARGET_ENV is required}"
RESTORE_AUTHORIZED_DB="${RESTORE_AUTHORIZED_DB:-$TARGET_DB}"

refuse() { echo "refusing: $*" >&2; exit 1; }

set -a
# shellcheck source=/dev/null
. "$RUNTIME_ENV"
set +a

: "${POSTGRES_ADMIN_USER:?POSTGRES_ADMIN_USER is required}"
: "${POSTGRES_MIGRATE_USER:?POSTGRES_MIGRATE_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"

[ "$TARGET_DB" = "$RESTORE_AUTHORIZED_DB" ] \
  || refuse "TARGET_DB ($TARGET_DB) is not the authorised restore database ($RESTORE_AUTHORIZED_DB)"
[ "$TARGET_DB" != "$POSTGRES_DB" ] \
  || refuse "refusing to prepare a restore over the deployed database ($POSTGRES_DB)"

psql_admin() {
  docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
    psql -v ON_ERROR_STOP=1 -U "$POSTGRES_ADMIN_USER" "$@"
}

exists="$(psql_admin -d postgres -At -c "SELECT count(*) FROM pg_database WHERE datname = '$TARGET_DB'")"
if [ "${exists:-0}" = "0" ]; then
  psql_admin -d postgres -c "CREATE DATABASE \"$TARGET_DB\" OWNER \"$POSTGRES_MIGRATE_USER\"" >/dev/null
fi

tables="$(psql_admin -d "$TARGET_DB" -At -c \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema IN ('core','auth')")"
[ "${tables:-0}" = "0" ] \
  || refuse "target $TARGET_DB already contains application tables ($tables); use a fresh database"

psql_admin -d "$TARGET_DB" \
  -v instance="$RESTORE_INSTANCE_ID" \
  -v target_env="$RESTORE_TARGET_ENV" <<'SQL'
CREATE TABLE IF NOT EXISTS public.restore_target_marker (
  instance_id text NOT NULL,
  target_env text NOT NULL
);
DELETE FROM public.restore_target_marker;
INSERT INTO public.restore_target_marker (instance_id, target_env)
VALUES (:'instance', :'target_env');
SQL

echo "RESTORE TARGET PREPARED: db=$TARGET_DB env=$RESTORE_TARGET_ENV instance=$RESTORE_INSTANCE_ID"
