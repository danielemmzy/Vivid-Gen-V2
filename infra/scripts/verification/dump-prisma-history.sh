#!/usr/bin/env bash
# Read the deployed Prisma migration history as JSON (names, checksums, completion)
# so rollback can compare it to the approved history. Read-only.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"

docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" run --rm --no-deps \
  --entrypoint /bin/sh migrate-auth -c \
  'node -e "const {PrismaClient}=require(\"@prisma/client\");const p=new PrismaClient();
p.\$queryRaw\`SELECT migration_name, checksum, finished_at, rolled_back_at, applied_steps_count FROM auth.\"_prisma_migrations\" ORDER BY migration_name\`
 .then(r=>{console.log(JSON.stringify(r));return p.\$disconnect()})
 .catch(()=>{process.exit(1)})"'
