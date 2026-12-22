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
: "${POSTGRES_ADMIN_USER:?POSTGRES_ADMIN_USER is required}"
: "${POSTGRES_MIGRATE_USER:?POSTGRES_MIGRATE_USER is required}"
: "${POSTGRES_APP_USER:?POSTGRES_APP_USER is required}"
: "${POSTGRES_AUTH_USER:?POSTGRES_AUTH_USER is required}"
[ "$TARGET_DB" != "$POSTGRES_DB" ] || { echo "refusing to restore over the deployed database ($POSTGRES_DB)" >&2; exit 1; }
[ -f "$BACKUP_FILE" ] || { echo "missing backup: $BACKUP_FILE" >&2; exit 1; }

# Positive target identity (instance + run marker + empty schema), shared with the
# executable regression in infra/scripts/verification/verify-restore-target.sh.
RESTORE_PSQL="docker compose -f $COMPOSE_FILE --env-file $RUNTIME_ENV exec -T postgres psql -v ON_ERROR_STOP=1 -U $POSTGRES_ADMIN_USER" \
  bash infra/scripts/verification/verify-restore-target.sh

# Backup integrity before touching the target.
[ -f "$BACKUP_FILE.sha256" ] || { echo "refusing: missing checksum $BACKUP_FILE.sha256" >&2; exit 1; }
sha256sum -c "$BACKUP_FILE.sha256" >/dev/null || { echo "refusing: backup checksum mismatch" >&2; exit 1; }
gpg --batch --yes --passphrase "$BACKUP_PASSPHRASE" --decrypt "$BACKUP_FILE" | gzip -t \
  || { echo "refusing: backup does not decrypt/decompress" >&2; exit 1; }

gpg --batch --yes --passphrase "$BACKUP_PASSPHRASE" --decrypt "$BACKUP_FILE" | gunzip \
  | docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
      psql -v ON_ERROR_STOP=1 -U "$POSTGRES_ADMIN_USER" -d "$TARGET_DB"

# Post-restore authority: the dump was taken with --no-owner/--no-privileges, so
# hand schema/table/sequence ownership back to the migrate role and re-grant the
# scoped runtime roles before verifying through those roles.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_ADMIN_USER" -d "$TARGET_DB" \
  -v migrate_user="$POSTGRES_MIGRATE_USER" \
  -v app_user="$POSTGRES_APP_USER" \
  -v auth_user="$POSTGRES_AUTH_USER" <<'SQL'
ALTER SCHEMA core OWNER TO :"migrate_user";
ALTER SCHEMA auth OWNER TO :"migrate_user";
REVOKE ALL ON SCHEMA core, auth FROM PUBLIC;
REVOKE CREATE ON SCHEMA core, auth FROM :"app_user", :"auth_user";
GRANT USAGE ON SCHEMA core TO :"app_user";
GRANT USAGE ON SCHEMA auth TO :"auth_user";

SELECT format('ALTER TABLE %I.%I OWNER TO %I', schemaname, tablename, :'migrate_user')
FROM pg_tables WHERE schemaname IN ('core', 'auth');
\gexec
SELECT format('ALTER SEQUENCE %I.%I OWNER TO %I', schemaname, sequencename, :'migrate_user')
FROM pg_sequences WHERE schemaname IN ('core', 'auth');
\gexec

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA core TO :"app_user";
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA core TO :"app_user";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA auth TO :"auth_user";
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA auth TO :"auth_user";

-- The API may read id/credits/emailVerified and update credits on auth."user"
-- only (same minimum as infra/scripts/deployment/grant-runtime-auth-access.sh).
GRANT USAGE ON SCHEMA auth TO :"app_user";
GRANT SELECT (id, credits, "emailVerified") ON auth."user" TO :"app_user";
GRANT UPDATE (credits) ON auth."user" TO :"app_user";
SQL

# Verification: row counts must be readable THROUGH the scoped runtime roles,
# on the application's own table set, before anyone claims the restore worked.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_ADMIN_USER" -d "$TARGET_DB" \
  -v app_user="$POSTGRES_APP_USER" \
  -v auth_user="$POSTGRES_AUTH_USER" <<'SQL'
SET ROLE :"app_user";
SELECT current_database() AS database, current_user AS role, count(*) AS projects FROM core.project;
SELECT count(*) AS generations FROM core.generation;
SELECT count(*) AS auth_users_visible_to_app FROM auth."user";
RESET ROLE;
SET ROLE :"auth_user";
SELECT current_user AS role, count(*) AS auth_users FROM auth."user";
RESET ROLE;
SQL
echo "RESTORE OK into $TARGET_DB (verify through the application before promoting)"
