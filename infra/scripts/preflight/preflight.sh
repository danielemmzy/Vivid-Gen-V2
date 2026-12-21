#!/usr/bin/env bash
# Read-only preflight for a production-shaped deploy. Never mutates anything.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
EXPECTED_SHA="${EXPECTED_SHA:-}"
EXPECTED_ENV="${EXPECTED_ENV:-production}"

fail() { printf 'FAIL %s\n' "$*" >&2; exit 1; }
ok()   { printf 'ok   %s\n' "$*"; }

# 1. Candidate identity: the deploy target must be the exact reviewed commit.
actual_sha="$(git rev-parse HEAD)"
[ -n "$EXPECTED_SHA" ] || fail "EXPECTED_SHA is required (candidate-bound deploy only)"
[ "$actual_sha" = "$EXPECTED_SHA" ] || fail "candidate mismatch: HEAD $actual_sha != expected $EXPECTED_SHA"
[ -z "$(git status --porcelain)" ] || fail "worktree is dirty; only a clean candidate may deploy"
ok "candidate $actual_sha clean and matching"

# 2. Environment identity: refuse to deploy the wrong environment by accident.
grep -qE "^APP_ENV=${EXPECTED_ENV}$" "$RUNTIME_ENV" || fail "$RUNTIME_ENV does not declare APP_ENV=${EXPECTED_ENV}"
ok "environment identity $EXPECTED_ENV"

# 3. Required configuration present (presence only; values are never printed).
for key in API_IMAGE FRONTEND_IMAGE POSTGRES_DB POSTGRES_APP_USER POSTGRES_APP_PASSWORD REDIS_PASSWORD; do
  grep -qE "^${key}=.+" "$RUNTIME_ENV" || fail "missing required setting $key in $RUNTIME_ENV"
done
ok "required configuration present"

# 4. Images must be pinned by digest, never a mutable tag.
grep -qE '^API_IMAGE=.*@sha256:[0-9a-f]{64}$' "$RUNTIME_ENV" || fail "API_IMAGE must be pinned by digest"
grep -qE '^FRONTEND_IMAGE=.*@sha256:[0-9a-f]{64}$' "$RUNTIME_ENV" || fail "FRONTEND_IMAGE must be pinned by digest"
ok "images pinned by digest"

# 5. Compose validates and publishes no database/Redis port.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" config --quiet || fail "compose configuration is invalid"
published="$(docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" config | grep -E 'published: "[0-9]+"' || true)"
if printf '%s' "$published" | grep -qE 'published: "(5432|6379)"'; then fail "a database or Redis port is published"; fi
ok "compose valid, no database/Redis port published"

# 6. Capacity floor (documented in docs/architecture/CAPACITY.md).
avail_mb="$(awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo)"
[ "$avail_mb" -ge 1500 ] || fail "only ${avail_mb}MB available; the production profile needs >= 1500MB before deploy"
disk_free_gb="$(df -Pk . | awk 'NR==2 {printf "%d", $4/1024/1024}')"
[ "$disk_free_gb" -ge 10 ] || fail "only ${disk_free_gb}GB free; keep >= 10GB for renders and backups"
ok "capacity floor: ${avail_mb}MB RAM, ${disk_free_gb}GB disk"

# 7. No conflicting stack from another run.
if docker compose -f "$COMPOSE_FILE" ps -q 2>/dev/null | grep -q .; then fail "a vividgen stack is already running; use deploy.sh or stop it first"; fi
ok "no conflicting running stack"

printf '\nPREFLIGHT PASSED (read-only; nothing was changed)\n'
