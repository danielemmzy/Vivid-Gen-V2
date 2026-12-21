#!/usr/bin/env bash
# Restore a backup into a DISPOSABLE database. Refuses the production database name.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
BACKUP_FILE="${BACKUP_FILE:?BACKUP_FILE is required}"
TARGET_DB="${TARGET_DB:?TARGET_DB is required}"
: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is required}"
: "${I_UNDERSTAND_THIS_IS_A_DISPOSABLE_DATABASE:?Set I_UNDERSTAND_THIS_IS_A_DISPOSABLE_DATABASE=1 to proceed}"
# Positive restore-target identity. A different name is NOT enough: the target
# must be a fresh database carrying the run marker that the operator created for
# exactly this restore, on the expected instance, with the expected role.
: "${RESTORE_INSTANCE_ID:?RESTORE_INSTANCE_ID is required (marker value written into the fresh database)}"
: "${RESTORE_TARGET_ENV:?RESTORE_TARGET_ENV is required}"
: "${RESTORE_AUTHORIZED_DB:?RESTORE_AUTHORIZED_DB is required (the database name authorized for this restore)}"
[ "$TARGET_DB" = "$RESTORE_AUTHORIZED_DB" ] || { echo "refusing: TARGET_DB ($TARGET_DB) is not the authorized restore database ($RESTORE_AUTHORIZED_DB)" >&2; exit 1; }

set -a
# shellcheck source=/dev/null
. "$RUNTIME_ENV"
set +a
[ "$TARGET_DB" != "$POSTGRES_DB" ] || { echo "refusing to restore over the deployed database ($POSTGRES_DB)" >&2; exit 1; }
[ -f "$BACKUP_FILE" ] || { echo "missing backup: $BACKUP_FILE" >&2; exit 1; }

# Positive target identity (instance + run marker + empty schema), shared with the
# executable regression in infra/scripts/verification/verify-restore-target.sh.
RESTORE_PSQL="docker compose -f $COMPOSE_FILE --env-file $RUNTIME_ENV exec -T postgres psql -v ON_ERROR_STOP=1 -U $POSTGRES_APP_USER" \
  bash infra/scripts/verification/verify-restore-target.sh

# Backup integrity before touching the target.
[ -f "$BACKUP_FILE.sha256" ] || { echo "refusing: missing checksum $BACKUP_FILE.sha256" >&2; exit 1; }
sha256sum -c "$BACKUP_FILE.sha256" >/dev/null || { echo "refusing: backup checksum mismatch" >&2; exit 1; }
gpg --batch --yes --passphrase "$BACKUP_PASSPHRASE" --decrypt "$BACKUP_FILE" | gzip -t \
  || { echo "refusing: backup does not decrypt/decompress" >&2; exit 1; }

gpg --batch --yes --passphrase "$BACKUP_PASSPHRASE" --decrypt "$BACKUP_FILE" | gunzip \
  | docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
      psql -v ON_ERROR_STOP=1 -U "$POSTGRES_APP_USER" -d "$TARGET_DB"

# Verification: schema + row counts must be readable through the application's
# own table set before anyone claims the restore worked.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_APP_USER" -d "$TARGET_DB" -c \
  "SELECT current_database(), (SELECT count(*) FROM core.project) AS projects, (SELECT count(*) FROM core.generation) AS generations;"
echo "RESTORE OK into $TARGET_DB (verify through the application before promoting)"
