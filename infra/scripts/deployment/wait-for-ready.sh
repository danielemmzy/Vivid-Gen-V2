#!/usr/bin/env bash
# Prove EVERY long-running service is ready — not just one.
#
# Regression this closes: the deploy loop used to accept the first "healthy"
# container in the whole project, so a healthy PostgreSQL made the deploy succeed
# while the API was still crash-looping.
#
# Exit codes: 0 all ready, 1 not ready within the deadline (deploy must fail).
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"
READINESS_TIMEOUT="${READINESS_TIMEOUT:-240}"

# Long-running services that must be healthy. One-shot migration jobs are NOT
# listed: they are validated by their own exit code during deploy.
REQUIRED_SERVICES=(postgres redis api frontend)
# Services with no healthcheck of their own: prove them alive and not restarted.
LIVENESS_SERVICES=(worker scheduler)
MAX_RESTARTS="${MAX_RESTARTS:-2}"

compose() { docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" "$@"; }

container_id() { compose ps -q "$1" 2>/dev/null | head -1; }

state_of() {
  # prints "<health-or-status>|<restartcount>|<exitcode>"
  local cid; cid="$(container_id "$1")"
  [ -n "$cid" ] || { printf 'missing|0|0\n'; return; }
  docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}|{{.RestartCount}}|{{.State.ExitCode}}' "$cid"
}

deadline=$(( $(date +%s) + READINESS_TIMEOUT ))
while :; do
  pending=()
  for svc in "${REQUIRED_SERVICES[@]}"; do
    state="$(state_of "$svc")"
    status="${state%%|*}"; rest="$(printf '%s' "$state" | cut -d'|' -f2)"; exitc="$(printf '%s' "$state" | cut -d'|' -f3)"
    case "$status" in
      healthy) ;;
      unhealthy|exited|dead|missing) echo "NOT READY: $svc status=$status exit=$exitc" >&2; exit 1 ;;
      *) pending+=("$svc=$status") ;;
    esac
    [ "$rest" -le "$MAX_RESTARTS" ] || { echo "NOT READY: $svc restarted $rest times" >&2; exit 1; }
  done
  for svc in "${LIVENESS_SERVICES[@]}"; do
    state="$(state_of "$svc")"
    status="${state%%|*}"; rest="$(printf '%s' "$state" | cut -d'|' -f2)"
    case "$status" in
      running) ;;
      exited|dead|missing) echo "NOT READY: $svc status=$status (required long-running service)" >&2; exit 1 ;;
      *) pending+=("$svc=$status") ;;
    esac
    [ "$rest" -le "$MAX_RESTARTS" ] || { echo "NOT READY: $svc restarted $rest times" >&2; exit 1; }
  done

  if [ "${#pending[@]}" -eq 0 ]; then
    echo "ALL SERVICES READY: ${REQUIRED_SERVICES[*]} healthy, ${LIVENESS_SERVICES[*]} running"
    exit 0
  fi
  if [ "$(date +%s)" -ge "$deadline" ]; then
    echo "READINESS TIMEOUT after ${READINESS_TIMEOUT}s: ${pending[*]}" >&2
    compose ps >&2 || true
    exit 1
  fi
  sleep 5
done
