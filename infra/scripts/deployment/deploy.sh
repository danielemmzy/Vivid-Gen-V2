#!/usr/bin/env bash
# Controlled deploy: preflight -> migrations -> services -> readiness -> receipt.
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

# Migrations run as a one-shot service, never as a side effect of app startup, so
# a failed migration cannot leave a half-started stack.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" run --rm api \
  python -m alembic upgrade head | tee "$RECEIPT_DIR/migrations.log"
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" run --rm api \
  python -m alembic current | tee "$RECEIPT_DIR/migrations-current.log"

docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" up -d --no-build \
  postgres redis | tee "$RECEIPT_DIR/start-infra.log"
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" up -d --no-build \
  api worker render-worker scheduler frontend | tee "$RECEIPT_DIR/start-app.log"

deadline=$(( $(date +%s) + 180 ))
until docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" ps --format json \
  | grep -q '"Health":"healthy"'; do
  [ "$(date +%s)" -lt "$deadline" ] || { echo "readiness timed out" | tee -a "$RECEIPT_DIR/deploy.log"; exit 1; }
  sleep 5
done

curl -fsS http://127.0.0.1:3000/api/health | tee "$RECEIPT_DIR/health.json"
printf '{"sha":"%s","environment":"%s","deployed_at":"%s"}\n' \
  "$EXPECTED_SHA" "$EXPECTED_ENV" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$RECEIPT_DIR/deploy-receipt.json"
echo "DEPLOY OK — receipt: $RECEIPT_DIR"
