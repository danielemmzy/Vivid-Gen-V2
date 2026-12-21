#!/usr/bin/env bash
# Negative control: a healthy PostgreSQL must NOT satisfy readiness while the API
# is down. Uses a fake `docker` shim, so no real Docker is required.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin"

cat > "$TMP/bin/docker" <<'SHIM'
#!/usr/bin/env bash
# fake compose: postgres healthy, api exited, frontend/redis healthy, worker running
case "$*" in
  *" ps -q postgres"*) echo pg1 ;;
  *" ps -q redis"*) echo rd1 ;;
  *" ps -q api"*) echo api1 ;;
  *" ps -q frontend"*) echo fe1 ;;
  *" ps -q worker"*) echo w1 ;;
  *" ps -q scheduler"*) echo s1 ;;
  *"inspect"*"pg1"*|*"inspect"*"rd1"*|*"inspect"*"fe1"*) echo "healthy|0|0" ;;
  *"inspect"*"api1"*) echo "exited|3|1" ;;
  *"inspect"*"w1"*|*"inspect"*"s1"*) echo "running|0|0" ;;
  *) exit 0 ;;
esac
SHIM
chmod +x "$TMP/bin/docker"

set +e
out="$(PATH="$TMP/bin:$PATH" READINESS_TIMEOUT=5 bash "$ROOT/infra/scripts/deployment/wait-for-ready.sh" 2>&1)"
code=$?
set -e

printf 'exit=%s\n%s\n' "$code" "$out"
if [ "$code" -eq 0 ]; then
  echo "FAIL: readiness passed while api was exited (regression)"; exit 1
fi
case "$out" in
  *"NOT READY: api"*) echo "PASS: exited api refused despite healthy postgres"; exit 0 ;;
  *) echo "FAIL: refusal did not name the unhealthy service"; exit 1 ;;
esac
