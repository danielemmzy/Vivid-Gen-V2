#!/usr/bin/env bash
# Roll the application back to an APPROVED, schema-compatible image PAIR.
#
# A previous digest alone proves nothing: the rollback is only authorised when
#   * both images match the manifest's approved rollback pair (no swapping one
#     image from another release),
#   * the deployed Alembic head is listed as compatible for that pair,
#   * the deployed Prisma migration count equals the pair's recorded count.
# Database migrations are never reversed here. When compatibility cannot be
# established the script refuses and points at reviewed forward repair.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
MANIFEST="${RELEASE_MANIFEST:-infra/release/release-manifest.json}"
TARGET_API_IMAGE="${TARGET_API_IMAGE:?TARGET_API_IMAGE (pinned digest) is required}"
TARGET_FRONTEND_IMAGE="${TARGET_FRONTEND_IMAGE:?TARGET_FRONTEND_IMAGE (pinned digest) is required}"

refuse() { echo "ROLLBACK REFUSED: $*" >&2; exit 1; }

for image in "$TARGET_API_IMAGE" "$TARGET_FRONTEND_IMAGE"; do
  printf '%s\n' "$image" | grep -qE '@sha256:[0-9a-f]{64}$' \
    || refuse "rollback requires an image digest, not a tag ($image)"
done

[ -f "$MANIFEST" ] || refuse "missing release manifest $MANIFEST"

read -r approved_api approved_frontend approved_heads <<<"$(python3 - "$MANIFEST" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
schema = m.get("schema") or {}
rb = m.get("rollback") or {}
heads = schema.get("rollback_compatible_heads") or []
history = schema.get("prisma_migrations") or []
if not rb.get("api") or not rb.get("frontend") or not heads or not history:
    print("", "", "")
else:
    print(rb["api"], rb["frontend"], ",".join(heads))
PY
)"
[ -n "${approved_api:-}" ] || refuse "manifest does not record an approved rollback pair (api, frontend, head list, Prisma history)"

# Exact pair: an arbitrary digest may not inherit another release's approval.
[ "$TARGET_API_IMAGE" = "$approved_api" ] \
  || refuse "backend digest is not the approved rollback image for this release"
[ "$TARGET_FRONTEND_IMAGE" = "$approved_frontend" ] \
  || refuse "frontend digest is not the approved rollback image for this release (mismatched pair)"

deployed_head="$(docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" --profile migrate run --rm migrate-core \
  python -m alembic current 2>/dev/null | grep -oE '[0-9]{4}_[a-z0-9_]+' | tail -1 || true)"
[ -n "$deployed_head" ] || refuse "cannot read the deployed Alembic head; compatibility unproven"
case ",$approved_heads," in
  *",$deployed_head,"*) ;;
  *) refuse "deployed head $deployed_head is not rollback-compatible for this pair (approved: $approved_heads) — use reviewed forward repair" ;;
esac

# Prisma compatibility is an exact migration HISTORY check (names + checksums +
# completion), not a count: two different histories can share a count.
tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT
python3 -c 'import json,sys
m=json.load(open(sys.argv[1]))
json.dump(((m.get("schema") or {}).get("prisma_migrations") or []), sys.stdout)' \
  "$MANIFEST" > "$tmpdir/approved.json"
[ -s "$tmpdir/approved.json" ] || refuse "manifest records no approved Prisma migration history for this pair"

COMPOSE_FILE="$COMPOSE_FILE" RUNTIME_ENV="$RUNTIME_ENV" \
  bash infra/scripts/verification/dump-prisma-history.sh > "$tmpdir/deployed.json" 2>/dev/null || true
[ -s "$tmpdir/deployed.json" ] || refuse "cannot read the deployed Prisma migration history; compatibility unproven"

bash infra/scripts/verification/prisma-history.sh "$tmpdir/deployed.json" "$tmpdir/approved.json" \
  || refuse "deployed Prisma history is not the approved history for this image pair — use reviewed forward repair"

echo "SCHEMA COMPATIBLE: alembic=$deployed_head and the approved Prisma history for this pair"

API_IMAGE="$TARGET_API_IMAGE" FRONTEND_IMAGE="$TARGET_FRONTEND_IMAGE" \
  docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" up -d --no-build \
  api worker scheduler frontend

COMPOSE_FILE="$COMPOSE_FILE" RUNTIME_ENV="$RUNTIME_ENV" bash infra/scripts/deployment/wait-for-ready.sh
echo "ROLLBACK OK to $TARGET_API_IMAGE / $TARGET_FRONTEND_IMAGE"
