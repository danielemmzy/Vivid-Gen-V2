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

read -r approved_api approved_frontend approved_heads prisma_count <<<"$(python3 - "$MANIFEST" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
schema = m.get("schema") or {}
rb = m.get("rollback") or {}
heads = schema.get("rollback_compatible_heads") or []
count = schema.get("prisma_migrations_applied")
if not rb.get("api") or not rb.get("frontend") or not heads or count is None:
    print("", "", "", "")
else:
    print(rb["api"], rb["frontend"], ",".join(heads), count)
PY
)"
[ -n "${approved_api:-}" ] || refuse "manifest does not record an approved rollback pair (api, frontend, head list, prisma count)"

# Exact pair: an arbitrary digest may not inherit another release's approval.
[ "$TARGET_API_IMAGE" = "$approved_api" ] \
  || refuse "backend digest is not the approved rollback image for this release"
[ "$TARGET_FRONTEND_IMAGE" = "$approved_frontend" ] \
  || refuse "frontend digest is not the approved rollback image for this release (mismatched pair)"

deployed_head="$(docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" run --rm api \
  python -m alembic current 2>/dev/null | grep -oE '[0-9]{4}_[a-z0-9_]+' | tail -1 || true)"
[ -n "$deployed_head" ] || refuse "cannot read the deployed Alembic head; compatibility unproven"
case ",$approved_heads," in
  *",$deployed_head,"*) ;;
  *) refuse "deployed head $deployed_head is not rollback-compatible for this pair (approved: $approved_heads) — use reviewed forward repair" ;;
esac

deployed_prisma="$(docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" run --rm frontend \
  node -e 'const {PrismaClient}=require("@prisma/client");const p=new PrismaClient();
  p.$queryRaw`SELECT count(*)::int AS n FROM auth."_prisma_migrations" WHERE finished_at IS NOT NULL`
   .then(r=>{console.log(r[0].n);return p.$disconnect()}).catch(()=>{process.exit(1)})' 2>/dev/null | tail -1 || true)"
[ -n "$deployed_prisma" ] || refuse "cannot read the deployed Prisma migration state; compatibility unproven"
[ "$deployed_prisma" = "$prisma_count" ] \
  || refuse "deployed Prisma migrations ($deployed_prisma) differ from the approved pair ($prisma_count) — use reviewed forward repair"

echo "SCHEMA COMPATIBLE: alembic=$deployed_head prisma_migrations=$deployed_prisma for the approved pair"

API_IMAGE="$TARGET_API_IMAGE" FRONTEND_IMAGE="$TARGET_FRONTEND_IMAGE" \
  docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" up -d --no-build \
  api worker scheduler frontend

COMPOSE_FILE="$COMPOSE_FILE" RUNTIME_ENV="$RUNTIME_ENV" bash infra/scripts/deployment/wait-for-ready.sh
echo "ROLLBACK OK to $TARGET_API_IMAGE / $TARGET_FRONTEND_IMAGE"
