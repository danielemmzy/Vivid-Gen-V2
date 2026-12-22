#!/usr/bin/env bash
# Negative controls for rollback authorisation (fake docker, no real stack).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin"
cat > "$TMP/bin/docker" <<'SHIM'
#!/usr/bin/env bash
case "$*" in
  *"alembic current"*) echo "0028_project_archive (head)" ;;
  *"_prisma_migrations"*) echo '[{"migration_name":"20260904154554_init_auth","checksum":"abc","finished_at":"2026-09-04","rolled_back_at":null,"applied_steps_count":1}]' ;;
  *" ps -q postgres"*) echo pg1 ;;
  *" ps -q redis"*) echo rd1 ;;
  *" ps -q api"*) echo api1 ;;
  *" ps -q frontend"*) echo fe1 ;;
  *" ps -q worker"*) echo w1 ;;
  *" ps -q scheduler"*) echo s1 ;;
  *"inspect"*w1*|*"inspect"*s1*) echo "running|0|0" ;;
  *"inspect"*) echo "healthy|0|0" ;;
  *" ps "*|*" up "*) exit 0 ;;
  *) exit 0 ;;
esac
SHIM
chmod +x "$TMP/bin/docker"

API_D=registry/api@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
FE_D=registry/frontend@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
OTHER=registry/api@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc
printf '{"schema":{"alembic_head":"0028_project_archive","rollback_compatible_heads":["0028_project_archive"],"prisma_migrations":[{"migration_name":"20260904154554_init_auth","checksum":"abc"}]},"rollback":{"api":"%s","frontend":"%s"}}' "$API_D" "$FE_D" > "$TMP/manifest.json"

run() { PATH="$TMP/bin:$PATH" RELEASE_MANIFEST="$TMP/manifest.json" COMPOSE_FILE=/dev/null RUNTIME_ENV=/dev/null \
        TARGET_API_IMAGE="$1" TARGET_FRONTEND_IMAGE="$2" bash "$ROOT/infra/scripts/rollback/rollback.sh"; }
pass=0; fail=0
check() { local d="$1" e="$2"; shift 2; set +e; out="$("$@" 2>&1)"; c=$?; set -e
  if [ "$c" -eq "$e" ]; then echo "PASS  $d"; pass=$((pass+1)); else echo "FAIL  $d (exit $c expected $e)"; echo "$out" | tail -2 | sed 's/^/      /'; fail=$((fail+1)); fi; }

check "approved pair rolls back" 0 run "$API_D" "$FE_D"
check "unapproved backend digest refused" 1 run "$OTHER" "$FE_D"
check "mismatched pair (approved api + wrong frontend) refused" 1 run "$API_D" "$OTHER"
check "mutable tag refused" 1 run "registry/api:latest" "$FE_D"
printf '\n%s passed, %s failed\n' "$pass" "$fail"; [ "$fail" -eq 0 ]
