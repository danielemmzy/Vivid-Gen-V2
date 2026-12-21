#!/usr/bin/env bash
# Negative controls for exact Prisma migration-history authority.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$ROOT"
A='[{"migration_name":"20260904154554_init_auth","checksum":"abc","finished_at":"2026-09-04","rolled_back_at":null,"applied_steps_count":1}]'
pass=0; fail=0
t() { local d="$1" e="$2" dep="$3" app="$4"; printf '%s' "$dep" > /tmp/d.json; printf '%s' "$app" > /tmp/a.json
  set +e; out=$(bash infra/scripts/verification/prisma-history.sh /tmp/d.json /tmp/a.json 2>&1); c=$?; set -e
  if [ "$c" = "$e" ]; then echo "PASS  $d"; pass=$((pass+1)); else echo "FAIL  $d (exit $c)"; echo "$out" | tail -1 | sed 's/^/      /'; fail=$((fail+1)); fi; }
set -e
t "approved history accepted" 0 "$A" "$A"
t "same count, different name refused" 1 '[{"migration_name":"20260904_other","checksum":"abc","finished_at":"x","applied_steps_count":1}]' "$A"
t "same name, different checksum refused" 1 '[{"migration_name":"20260904154554_init_auth","checksum":"zzz","finished_at":"x","applied_steps_count":1}]' "$A"
t "failed migration refused" 1 '[{"migration_name":"20260904154554_init_auth","checksum":"abc","finished_at":null,"applied_steps_count":1}]' "$A"
t "rolled back migration refused" 1 '[{"migration_name":"20260904154554_init_auth","checksum":"abc","finished_at":"x","rolled_back_at":"y","applied_steps_count":1}]' "$A"
t "missing extra approved migration refused" 1 "$A" '[{"migration_name":"20260904154554_init_auth","checksum":"abc","finished_at":"x","applied_steps_count":1},{"migration_name":"20261001_second","checksum":"def","finished_at":"x","applied_steps_count":1}]'
printf '%s passed, %s failed\n' "$pass" "$fail"; [ "$fail" -eq 0 ]
