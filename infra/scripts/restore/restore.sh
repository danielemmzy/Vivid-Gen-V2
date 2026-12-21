#!/usr/bin/env bash
# Restore a backup into a DISPOSABLE database. Refuses the production database name.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
BACKUP_FILE="${BACKUP_FILE:?BACKUP_FILE is required}"
TARGET_DB="${TARGET_DB:?TARGET_DB is required}"
: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is required}"
: "${I_UNDERSTAND_THIS_IS_A_DISPOSABLE_DATABASE:?Set I_UNDERSTAND_THIS_IS_A_DISPOSABLE_DATABASE=1 to proceed}"

set -a; . "$RUNTIME_ENV"; set +a
[ "$TARGET_DB" != "$POSTGRES_DB" ] || { echo "refusing to restore over the deployed database ($POSTGRES_DB)" >&2; exit 1; }
[ -f "$BACKUP_FILE" ] || { echo "missing backup: $BACKUP_FILE" >&2; exit 1; }

gpg --batch --yes --passphrase "$BACKUP_PASSPHRASE" --decrypt "$BACKUP_FILE" | gunzip \
  | docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
      psql -v ON_ERROR_STOP=1 -U "$POSTGRES_APP_USER" -d "$TARGET_DB"

# Verification: schema + row counts must be readable through the application's
# own table set before anyone claims the restore worked.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_APP_USER" -d "$TARGET_DB" -c \
  "SELECT current_database(), (SELECT count(*) FROM core.project) AS projects, (SELECT count(*) FROM core.generation) AS generations;"
echo "RESTORE OK into $TARGET_DB (verify through the application before promoting)"
