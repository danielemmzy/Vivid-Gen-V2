#!/usr/bin/env bash
# Encrypted, verified PostgreSQL backup into a run-scoped directory.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
BACKUP_DIR="${BACKUP_DIR:-var/backups/postgres}"
KEEP_DAYS="${KEEP_DAYS:-14}"
: "${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE is required (use a vault, never a file in Git)}"

mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="$BACKUP_DIR/vividgen-$stamp.sql.gz.gpg"

set -a
# shellcheck source=/dev/null
. "$RUNTIME_ENV"
set +a
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" exec -T postgres \
  pg_dump --no-owner --no-privileges -U "$POSTGRES_APP_USER" "$POSTGRES_DB" \
  | gzip -9 | gpg --batch --yes --symmetric --cipher-algo AES256 \
      --passphrase "$BACKUP_PASSPHRASE" --output "$target"

# Integrity proof: the archive must decrypt and list without error.
gpg --batch --yes --passphrase "$BACKUP_PASSPHRASE" --decrypt "$target" | gzip -t

sha256sum "$target" > "$target.sha256"
find "$BACKUP_DIR" -name 'vividgen-*.sql.gz.gpg' -mtime "+$KEEP_DAYS" -delete
echo "BACKUP OK $target"
