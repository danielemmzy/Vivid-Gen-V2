#!/usr/bin/env bash
# Roll the application back to a previously deployed image digest.
#
# This reverses the *application* only. It never reverses a database migration:
# see docs/operations/MIGRATION_RUNBOOK.md for that decision tree.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
TARGET_API_IMAGE="${TARGET_API_IMAGE:?TARGET_API_IMAGE (pinned digest) is required}"
TARGET_FRONTEND_IMAGE="${TARGET_FRONTEND_IMAGE:?TARGET_FRONTEND_IMAGE (pinned digest) is required}"

printf '%s\n' "$TARGET_API_IMAGE" | grep -qE '@sha256:[0-9a-f]{64}$' || { echo "rollback requires an image digest, not a tag" >&2; exit 1; }
printf '%s\n' "$TARGET_FRONTEND_IMAGE" | grep -qE '@sha256:[0-9a-f]{64}$' || { echo "rollback requires an image digest, not a tag" >&2; exit 1; }

# The previous app image must be compatible with the current schema. If the last
# deploy applied a destructive migration, application rollback is invalid and the
# forward-repair path in the migration runbook must be used instead.
API_IMAGE="$TARGET_API_IMAGE" FRONTEND_IMAGE="$TARGET_FRONTEND_IMAGE" \
  docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" up -d --no-build \
  api worker render-worker scheduler frontend

curl -fsS http://127.0.0.1:3000/api/health
echo "ROLLBACK OK to $TARGET_API_IMAGE / $TARGET_FRONTEND_IMAGE"
