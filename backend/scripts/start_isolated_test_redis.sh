#!/bin/sh
set -eu

: "${REDIS_TEST_PASSWORD:?REDIS_TEST_PASSWORD is required}"
: "${VIVIDGEN_TEST_INSTANCE_ID:?VIVIDGEN_TEST_INSTANCE_ID is required}"

redis-server --appendonly yes --save "" --requirepass "$REDIS_TEST_PASSWORD" &
redis_pid=$!

attempt=0
until redis-cli -a "$REDIS_TEST_PASSWORD" -n 15 ping >/dev/null 2>&1; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 30 ]; then
    kill "$redis_pid" 2>/dev/null || true
    exit 1
  fi
  sleep 1
done

redis-cli -a "$REDIS_TEST_PASSWORD" -n 15 SET vividgen:test-instance-id "$VIVIDGEN_TEST_INSTANCE_ID" >/dev/null
wait "$redis_pid"
