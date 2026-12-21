#!/usr/bin/env bash
# Positive restore-target proof, extracted so it can be executed without Docker.
#
# A different database *name* proves nothing: two PostgreSQL instances can both
# host a database called `vividgen_restore_check`. Authorisation therefore needs
# the run marker written into the authorised instance AND an empty application
# schema. Callers pass a psql command prefix (RESTORE_PSQL) so the same logic runs
# in Compose (`docker compose exec -T postgres psql ...`) and in tests (local psql).
set -euo pipefail

: "${RESTORE_PSQL:?RESTORE_PSQL is required (psql command prefix)}"
: "${TARGET_DB:?TARGET_DB is required}"
: "${RESTORE_AUTHORIZED_DB:?RESTORE_AUTHORIZED_DB is required}"
: "${RESTORE_INSTANCE_ID:?RESTORE_INSTANCE_ID is required}"
: "${RESTORE_TARGET_ENV:?RESTORE_TARGET_ENV is required}"

refuse() { echo "refusing: $*" >&2; exit 1; }

[ "$TARGET_DB" = "$RESTORE_AUTHORIZED_DB" ] \
  || refuse "TARGET_DB ($TARGET_DB) is not the authorized restore database ($RESTORE_AUTHORIZED_DB)"

# 1. The target database must exist on whatever instance we reached.
exists="$($RESTORE_PSQL -d postgres -At -c "SELECT count(*) FROM pg_database WHERE datname = '$TARGET_DB'" 2>/dev/null || true)"
[ "${exists:-0}" = "1" ] || refuse "database $TARGET_DB does not exist on the inspected instance"

# 2. The instance must carry this run's marker with the expected environment.
marker="$($RESTORE_PSQL -d "$TARGET_DB" -At -c \
  "SELECT instance_id || '|' || target_env FROM public.restore_target_marker LIMIT 1" 2>/dev/null || true)"
[ "$marker" = "$RESTORE_INSTANCE_ID|$RESTORE_TARGET_ENV" ] \
  || refuse "instance marker '${marker:-none}' does not authorise this restore (expected '$RESTORE_INSTANCE_ID|$RESTORE_TARGET_ENV')"

# 3. The target must still be empty of application tables.
tables="$($RESTORE_PSQL -d "$TARGET_DB" -At -c \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema IN ('core','auth')")"
[ "$tables" = "0" ] || refuse "target $TARGET_DB already contains application tables ($tables)"

echo "RESTORE TARGET OK: instance=$RESTORE_INSTANCE_ID env=$RESTORE_TARGET_ENV db=$TARGET_DB (empty)"
