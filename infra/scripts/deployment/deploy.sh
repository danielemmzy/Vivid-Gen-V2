#!/usr/bin/env bash
# Controlled deploy: preflight -> marker -> migrations -> services -> readiness -> receipt.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
RECEIPT_DIR="${RECEIPT_DIR:-infra/evidence/$(date -u +%Y%m%dT%H%M%SZ)}"
export EXPECTED_SHA="${EXPECTED_SHA:?EXPECTED_SHA is required}"
export EXPECTED_ENV="${EXPECTED_ENV:-production}"

mkdir -p "$RECEIPT_DIR"
bash infra/scripts/preflight/preflight.sh | tee "$RECEIPT_DIR/preflight.log"

# Record the target we could roll back to before changing anything.
previous_api="$(docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" ps -q api 2>/dev/null | head -1 || true)"
if [ -n "$previous_api" ]; then
  docker inspect --format '{{.Config.Image}}' "$previous_api" > "$RECEIPT_DIR/previous-api-image.txt"
fi

# Migrations run as one-shot jobs, never as a side effect of app startup, so a
# failed migration cannot leave a half-started stack.
#
# Order matters and both authorities must run:
#   1. Alembic owns the `core` schema and runs as the non-superuser migrate role.
#   2. Prisma owns the `auth` schema (frontend/prisma/migrations) and is applied by
#      the frontend image's own migrate command as the migrate role. Alembic alone
#      does NOT create the auth tables the API reads.
set -a
# shellcheck source=/dev/null
. "$RUNTIME_ENV"
set +a
# Release manifest: refuse to deploy a candidate that does not match the reviewed
# manifest (commit, digests, migration inventory). A template manifest is not a
# receipt, so this fails until Milestone B populates it from real builds.
RELEASE_MANIFEST="${RELEASE_MANIFEST:-infra/release/release-manifest.json}"
[ -f "$RELEASE_MANIFEST" ] || { echo "missing release manifest: $RELEASE_MANIFEST" >&2; exit 1; }
python3 infra/scripts/verification/verify-release-manifest.py \
  "$RELEASE_MANIFEST" --sha "$EXPECTED_SHA" --env "$EXPECTED_ENV" --runtime-env "$RUNTIME_ENV" \
  | tee "$RECEIPT_DIR/release-manifest.log"

# --wait blocks until postgres and redis pass their healthchecks, so the marker
# bootstrap cannot race the database.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" up -d --no-build --wait postgres redis \
  | tee "$RECEIPT_DIR/start-infra.log"

# Seed the positive migration target marker as the ADMIN role. The application
# and migrate roles cannot write it; the migrate role can only read it.
MIGRATION_TARGET_INSTANCE_ID="${MIGRATION_TARGET_INSTANCE_ID:?MIGRATION_TARGET_INSTANCE_ID is required}" \
  EXPECTED_ENV="$EXPECTED_ENV" \
  bash infra/scripts/deployment/bootstrap-target-marker.sh \
  | tee "$RECEIPT_DIR/migration-target-marker.log"

# Verify the *effective* migration connection in the same one-shot migration job
# and environment Alembic will use. The verifier requires the non-superuser
# migrate role, not the application role.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" --profile migrate run --rm \
  -e MIGRATION_TARGET_ENV="$EXPECTED_ENV" \
  -e MIGRATION_TARGET_INSTANCE_ID="${MIGRATION_TARGET_INSTANCE_ID:-}" \
  migrate-core python /opt/verify/verify-migration-target.py \
  | tee "$RECEIPT_DIR/migration-target.txt"
target_status=${PIPESTATUS[0]}
if [ "$target_status" -ne 0 ]; then
  echo "migration target refused; no migration was run" >&2
  exit 1
fi

docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" --profile migrate run --rm migrate-core \
  python -m alembic upgrade head | tee "$RECEIPT_DIR/migrations-alembic.log"
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" --profile migrate run --rm migrate-core \
  python -m alembic current | tee "$RECEIPT_DIR/migrations-alembic-current.log"
# Prisma owns the auth schema and has its own connection (AUTH_MIGRATION_DATABASE_URL
# in the frontend image). ONE authoritative invocation runs verify -> migrate inside
# the same one-shot job with the same environment, so the identity can never differ
# between the check and the write.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" --profile migrate run --rm \
  -e MIGRATION_TARGET_ENV="$EXPECTED_ENV" \
  -e MIGRATION_TARGET_INSTANCE_ID="${MIGRATION_TARGET_INSTANCE_ID:-}" \
  migrate-auth | tee "$RECEIPT_DIR/migrations-prisma.log"
prisma_status=${PIPESTATUS[0]}
if [ "$prisma_status" -ne 0 ]; then
  echo "Prisma verification or migration failed; deployment aborted" >&2
  exit 1
fi

# The API reads/writes credits and the verification flag on auth."user"; give
# the app role only those column privileges (admin role, idempotent, after the
# auth table exists).
bash infra/scripts/deployment/grant-runtime-auth-access.sh \
  | tee "$RECEIPT_DIR/runtime-auth-access.log"

docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" up -d --no-build \
  api worker scheduler frontend | tee "$RECEIPT_DIR/start-app.log"

# EVERY required long-running service must be ready; one healthy service is not
# enough (see infra/scripts/deployment/wait-for-ready.sh).
if ! COMPOSE_FILE="$COMPOSE_FILE" RUNTIME_ENV="$RUNTIME_ENV" \
     bash infra/scripts/deployment/wait-for-ready.sh 2>&1 | tee "$RECEIPT_DIR/readiness.log"; then
  docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" ps | tee -a "$RECEIPT_DIR/deploy.log"
  docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" logs --tail 80 | tee -a "$RECEIPT_DIR/deploy.log"
  echo "DEPLOY FAILED: a required service is not ready (no receipt written)" >&2
  exit 1
fi

curl -fsS http://127.0.0.1:3000/api/health | tee "$RECEIPT_DIR/health.json"
printf '{"sha":"%s","environment":"%s","deployed_at":"%s"}\n' \
  "$EXPECTED_SHA" "$EXPECTED_ENV" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$RECEIPT_DIR/deploy-receipt.json"
echo "DEPLOY OK — receipt: $RECEIPT_DIR"
