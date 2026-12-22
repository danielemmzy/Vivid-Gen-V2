#!/usr/bin/env bash
# Read the deployed Prisma migration history as JSON (names, checksums, completion)
# so rollback can compare it to the approved history. Read-only.
#
# The generated client lives at /app/generated/prisma (see schema.prisma), so it
# is required first; @prisma/client remains a fallback for a default layout.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-infra/docker/compose.production.yml}"
RUNTIME_ENV="${RUNTIME_ENV:-infra/docker/runtime.env}"

docker compose -f "$COMPOSE_FILE" --env-file "$RUNTIME_ENV" run --rm --no-deps \
  --entrypoint /bin/sh migrate-auth -c \
  'node -e "let mod;try{mod=require(\"/app/generated/prisma\")}catch(e){mod=require(\"@prisma/client\")};const {PrismaClient}=mod;const p=new PrismaClient();
p.\$queryRaw\`SELECT migration_name, checksum, finished_at, rolled_back_at, applied_steps_count FROM auth.\"_prisma_migrations\" ORDER BY migration_name\`
 .then(r=>{console.log(JSON.stringify(r));return p.\$disconnect()})
 .catch(()=>{process.exit(1)})"'
