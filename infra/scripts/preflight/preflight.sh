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
for key in \
  API_IMAGE FRONTEND_IMAGE \
  POSTGRES_DB \
  POSTGRES_ADMIN_USER POSTGRES_ADMIN_PASSWORD \
  POSTGRES_MIGRATE_USER POSTGRES_MIGRATE_PASSWORD \
  POSTGRES_APP_USER POSTGRES_APP_PASSWORD \
  POSTGRES_AUTH_USER POSTGRES_AUTH_PASSWORD \
  REDIS_PASSWORD \
  BACKEND_DATABASE_URL BACKEND_MIGRATION_DATABASE_URL \
  AUTH_DATABASE_URL AUTH_MIGRATION_DATABASE_URL \
  MIGRATION_TARGET_INSTANCE_ID; do
  grep -qE "^${key}=.+" "$RUNTIME_ENV" || fail "missing required setting $key in $RUNTIME_ENV"
done
ok "required configuration present"

# 4. Images must be pinned by digest, never a mutable tag.
grep -qE '^API_IMAGE=.*@sha256:[0-9a-f]{64}$' "$RUNTIME_ENV" || fail "API_IMAGE must be pinned by digest"
grep -qE '^FRONTEND_IMAGE=.*@sha256:[0-9a-f]{64}$' "$RUNTIME_ENV" || fail "FRONTEND_IMAGE must be pinned by digest"
ok "images pinned by digest"

# 5. Connection contract: four distinct roles, each URL carrying exactly the
#    role and database it is authorised for, and an explicit synthetic identity
#    for any non-production run. Secrets are never printed.
python3 - "$RUNTIME_ENV" "$EXPECTED_ENV" <<'PY'
import re
import sys
from urllib.parse import parse_qs, urlsplit

path, expected_env = sys.argv[1], sys.argv[2]
values: dict[str, str] = {}
with open(path, encoding="utf-8") as handle:
    for line in handle:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()


def fail(message: str) -> "NoReturn":  # type: ignore[name-defined]
    print(f"FAIL {message}", file=sys.stderr)
    raise SystemExit(1)


def need(key: str) -> str:
    value = values.get(key, "")
    if not value:
        fail(f"missing required setting {key}")
    return value


def parse(key: str, scheme: str):
    parts = urlsplit(need(key))
    if parts.scheme != scheme:
        fail(f"{key} must use {scheme}:// (found {parts.scheme}://)")
    return parts


db = need("POSTGRES_DB")
admin = need("POSTGRES_ADMIN_USER")
migrate = need("POSTGRES_MIGRATE_USER")
app = need("POSTGRES_APP_USER")
auth = need("POSTGRES_AUTH_USER")
for key in (
    "POSTGRES_ADMIN_PASSWORD",
    "POSTGRES_MIGRATE_PASSWORD",
    "POSTGRES_APP_PASSWORD",
    "POSTGRES_AUTH_PASSWORD",
    "REDIS_PASSWORD",
):
    need(key)

if len({admin, migrate, app, auth}) != 4:
    fail("database roles must be four distinct identities (admin, migrate, app, auth)")


def expect_role(parts, key: str, role: str) -> None:
    if (parts.username or "") != role:
        fail(f"{key} must authenticate as {role}, not {parts.username or '<none>'}")
    if parts.path.lstrip("/") != db:
        fail(f"{key} must target database {db}")
    if parts.hostname not in {"postgres", "127.0.0.1", "localhost"}:
        fail(f"{key} must target the compose data network")


expect_role(parse("BACKEND_DATABASE_URL", "postgresql+asyncpg"), "BACKEND_DATABASE_URL", app)
expect_role(
    parse("BACKEND_MIGRATION_DATABASE_URL", "postgresql+asyncpg"),
    "BACKEND_MIGRATION_DATABASE_URL",
    migrate,
)
auth_runtime = parse("AUTH_DATABASE_URL", "postgresql")
expect_role(auth_runtime, "AUTH_DATABASE_URL", auth)
if (parse_qs(auth_runtime.query).get("schema") or [""])[0] != "auth":
    fail("AUTH_DATABASE_URL must set ?schema=auth")
auth_migrate = parse("AUTH_MIGRATION_DATABASE_URL", "postgresql")
expect_role(auth_migrate, "AUTH_MIGRATION_DATABASE_URL", migrate)
if (parse_qs(auth_migrate.query).get("schema") or [""])[0] != "auth":
    fail("AUTH_MIGRATION_DATABASE_URL must set ?schema=auth")

need("MIGRATION_TARGET_INSTANCE_ID")

uuid_re = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
synthetic_keys = (
    "VIVIDGEN_EXTERNAL_EFFECTS_DISABLED",
    "VIVIDGEN_SYNTHETIC_INSTANCE_ID",
    "VIVIDGEN_EXPECTED_SYNTHETIC_INSTANCE_ID",
)
if expected_env == "production":
    if values.get("GENERATION_PROVIDER") == "fake":
        fail("GENERATION_PROVIDER=fake is forbidden in production")
    for key in synthetic_keys:
        if values.get(key):
            fail(f"{key} is forbidden in production")
else:
    if values.get("VIVIDGEN_EXTERNAL_EFFECTS_DISABLED") != "true":
        fail("non-production deploy must declare VIVIDGEN_EXTERNAL_EFFECTS_DISABLED=true")
    if values.get("GENERATION_PROVIDER") != "fake":
        fail("non-production synthetic deploy requires GENERATION_PROVIDER=fake")
    if values.get("EMAIL_PROVIDER") != "capture":
        fail("non-production synthetic deploy requires EMAIL_PROVIDER=capture")
    synthetic_id = values.get("VIVIDGEN_SYNTHETIC_INSTANCE_ID", "")
    if not uuid_re.match(synthetic_id):
        fail("VIVIDGEN_SYNTHETIC_INSTANCE_ID must be a canonical lowercase UUID")
    if values.get("VIVIDGEN_EXPECTED_SYNTHETIC_INSTANCE_ID") != synthetic_id:
        fail("VIVIDGEN_EXPECTED_SYNTHETIC_INSTANCE_ID must equal VIVIDGEN_SYNTHETIC_INSTANCE_ID")

print("ok   runtime contract: four distinct roles, scoped URLs, explicit migration target")
PY
ok "connection and isolation contract"

# 6. Compose validates and publishes no database/Redis port.
docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" config --quiet || fail "compose configuration is invalid"
published="$(docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" config | grep -E 'published: "[0-9]+"' || true)"
if printf '%s' "$published" | grep -qE 'published: "(5432|6379)"'; then fail "a database or Redis port is published"; fi
ok "compose valid, no database/Redis port published"

# 7. Capacity floor (documented in docs/architecture/CAPACITY.md).
# /proc/meminfo is absent under Git Bash on Windows, so fall back to the Windows
# CIM probe. If neither source works, fail honestly instead of guessing.
probe_available_mb() {
  # Git Bash exposes a /proc/meminfo without MemAvailable; only use the proc
  # source when it actually carries the field, otherwise fall through to CIM.
  if [ -r /proc/meminfo ] \
     && awk '/MemAvailable/ {found=1} END {exit !found}' /proc/meminfo 2>/dev/null; then
    awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo
    return 0
  fi
  if command -v powershell.exe >/dev/null 2>&1; then
    local kb
    kb="$(powershell.exe -NoProfile -NonInteractive -Command \
      '[int64](Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory' 2>/dev/null \
      | tr -d '\r' | tr -d '[:space:]')"
    case "$kb" in
      ''|*[!0-9]*) return 1 ;;
    esac
    printf '%d' "$((kb / 1024))"
    return 0
  fi
  return 1
}
avail_mb="$(probe_available_mb)" || fail "cannot determine available memory (no /proc/meminfo and no Windows CIM probe)"
[ "$avail_mb" -ge 1500 ] || fail "only ${avail_mb}MB available; the production profile needs >= 1500MB before deploy"
disk_free_gb="$(df -Pk . | awk 'NR==2 {printf "%d", $4/1024/1024}')"
[ "$disk_free_gb" -ge 10 ] || fail "only ${disk_free_gb}GB free; keep >= 10GB for renders and backups"
ok "capacity floor: ${avail_mb}MB RAM, ${disk_free_gb}GB disk"

# 8. No conflicting stack from another run.
if docker compose -f "$COMPOSE_FILE" ps -q 2>/dev/null | grep -q .; then fail "a vividgen stack is already running; use deploy.sh or stop it first"; fi
ok "no conflicting running stack"

printf '\nPREFLIGHT PASSED (read-only; nothing was changed)\n'
