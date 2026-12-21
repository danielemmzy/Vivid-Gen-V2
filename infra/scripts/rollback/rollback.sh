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

# Schema compatibility is part of the rollback authorization. A previous image
# digest alone does not prove the old code can run against the deployed schema, so
# the release manifest lists the schema heads that image supports and this script
# refuses any other head.
MANIFEST="${RELEASE_MANIFEST:-infra/release/release-manifest.json}"
[ -f "$MANIFEST" ] || { echo "refusing: missing release manifest $MANIFEST" >&2; exit 1; }
compatible="$(python3 -c "import json,sys;print(' '.join(json.load(open('$MANIFEST'))['schema']['rollback_compatible_heads']))" 2>/dev/null || true)"
[ -n "$compatible" ] || { echo "refusing: manifest records no rollback-compatible schema heads" >&2; exit 1; }
deployed_head="$(docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" run --rm api \
  python -m alembic current 2>/dev/null | grep -oE '[0-9]{4}_[a-z0-9_]+' | tail -1)"
[ -n "$deployed_head" ] || { echo "refusing: cannot read the deployed schema head" >&2; exit 1; }
case " $compatible " in
  *" $deployed_head "*) echo "schema compatible: deployed head $deployed_head is approved for this rollback" ;;
  *) echo "refusing: deployed head $deployed_head is NOT rollback-compatible (approved: $compatible). Use forward repair." >&2; exit 1 ;;
esac
API_IMAGE="$TARGET_API_IMAGE" FRONTEND_IMAGE="$TARGET_FRONTEND_IMAGE" \
  docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" up -d --no-build \
  api worker render-worker scheduler frontend

curl -fsS http://127.0.0.1:3000/api/health
echo "ROLLBACK OK to $TARGET_API_IMAGE / $TARGET_FRONTEND_IMAGE"
