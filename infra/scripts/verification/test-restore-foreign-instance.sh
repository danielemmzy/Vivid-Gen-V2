#!/usr/bin/env bash
# Regression: a foreign PostgreSQL instance that hosts the SAME database name
# must be refused. Two disposable clusters, both with a database called
# vividgen_restore_check; only one carries this run's marker.
#
# Requires local PostgreSQL binaries (initdb/pg_ctl/psql). Skips with exit 77 when
# they are unavailable so a CI lane can report the dependency honestly.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
PGBIN="${PGBIN:-/usr/lib/postgresql/16/bin}"
command -v "$PGBIN/initdb" >/dev/null 2>&1 || { echo "SKIP: PostgreSQL binaries not available (set PGBIN)"; exit 77; }

TMP="$(mktemp -d)"; CLUSTERS=()
cleanup() {
  for c in "${CLUSTERS[@]:-}"; do
    if [ -n "$c" ]; then
      "$PGBIN/pg_ctl" -D "$c/data" stop -m immediate >/dev/null 2>&1 || true
    fi
  done
  rm -rf "$TMP"
}
trap cleanup EXIT

start_cluster() { # $1=name $2=port
  "$PGBIN/initdb" -D "$TMP/$1/data" -U vgrestore --auth=trust >/dev/null 2>&1
  "$PGBIN/pg_ctl" -D "$TMP/$1/data" -o "-p $2 -c listen_addresses=127.0.0.1 -c shared_buffers=24MB -c unix_socket_directories=$TMP/$1" \
    -l "$TMP/$1/pg.log" start >/dev/null 2>&1
  CLUSTERS+=("$TMP/$1")
  for _ in $(seq 1 30); do "$PGBIN/psql" -h 127.0.0.1 -p "$2" -U vgrestore -d postgres -c '' >/dev/null 2>&1 && return 0; sleep 0.5; done
  return 1
}

start_cluster authorized 55441 || { echo "FAIL: could not start cluster"; exit 1; }
start_cluster foreign 55442    || { echo "FAIL: could not start cluster"; exit 1; }

DB=vividgen_restore_check
RUN=run-2026-12-21-a
for port in 55441 55442; do
  "$PGBIN/psql" -h 127.0.0.1 -p "$port" -U vgrestore -d postgres -q -c "CREATE DATABASE $DB"
done
# Marker only on the authorised instance.
"$PGBIN/psql" -h 127.0.0.1 -p 55441 -U vgrestore -d "$DB" -q -c \
  "CREATE TABLE public.restore_target_marker(instance_id text, target_env text); INSERT INTO public.restore_target_marker VALUES ('$RUN','staging')"

run_check() { # $1=port
  RESTORE_PSQL="$PGBIN/psql -h 127.0.0.1 -p $1 -U vgrestore" \
  TARGET_DB=$DB RESTORE_AUTHORIZED_DB=$DB RESTORE_INSTANCE_ID=$RUN RESTORE_TARGET_ENV=staging \
  bash "$ROOT/infra/scripts/verification/verify-restore-target.sh"
}

pass=0; fail=0
check() { # $1=description $2=expected-exit $3=command…
  local desc="$1" expected="$2"; shift 2
  set +e; out="$("$@" 2>&1)"; code=$?; set -e
  if [ "$code" -eq "$expected" ]; then echo "PASS  $desc"; pass=$((pass+1));
  else echo "FAIL  $desc (exit $code, expected $expected)"; printf '      %s\n' "${out//$'
'/$'
'      }"; fail=$((fail+1)); fi
}

check "authorized instance is accepted" 0 run_check 55441
check "same database name on a foreign instance is refused" 1 run_check 55442

# The foreign database must be untouched by the refusal.
foreign_tables="$("$PGBIN/psql" -h 127.0.0.1 -p 55442 -U vgrestore -d "$DB" -At -c \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema IN ('core','auth')")"
if [ "$foreign_tables" = "0" ]; then echo "PASS  foreign database left unchanged"; pass=$((pass+1));
else echo "FAIL  foreign database was modified"; fail=$((fail+1)); fi

# A wrong marker on the authorised instance is refused.
"$PGBIN/psql" -h 127.0.0.1 -p 55441 -U vgrestore -d "$DB" -q -c "UPDATE public.restore_target_marker SET instance_id='other-run'"
check "mismatched run marker is refused" 1 run_check 55441

printf '\n%s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
