#!/usr/bin/env bash
# Prove the production migration/runtime topology in the Compose file:
#   * the frontend joins the private database network ONLY with the auth-scoped role;
#   * core migrations run as the non-superuser migrate role in `migrate-core`,
#     never as the application role and never as the postgres superuser;
#   * the one-shot migrate-auth job uses the same frontend image, runs the target
#     verifier BEFORE `prisma migrate deploy`, and runs as the migrate role;
#   * the postgres bootstrap creates the four least-privilege roles;
#   * deploy.sh bootstraps the target marker and propagates migration failures.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
COMPOSE="$ROOT/infra/docker/compose.production.yml"
DEPLOY="$ROOT/infra/scripts/deployment/deploy.sh"
GRANT="$ROOT/infra/scripts/deployment/grant-runtime-auth-access.sh"
python3 - "$COMPOSE" "$DEPLOY" "$GRANT" <<'PY'
import sys, yaml

compose = yaml.safe_load(open(sys.argv[1]))
services = compose["services"]
deploy = open(sys.argv[2]).read()
problems = []
checks = []

fe = services["frontend"]
if "edge" not in (fe.get("networks") or []):
    problems.append("frontend is not on the edge network")
if "data" not in (fe.get("networks") or []):
    problems.append("frontend is not on the private database network (auth reads would fail)")
else:
    checks.append("frontend joins edge + private data network")
fe_env = fe.get("environment") or {}
if "AUTH_DATABASE_URL" not in str(fe_env.get("DATABASE_URL", "")):
    problems.append("frontend does not use the auth-scoped AUTH_DATABASE_URL")
else:
    checks.append("frontend uses the auth-scoped connection")
if fe.get("ports") != ["127.0.0.1:3000:3000"]:
    problems.append("frontend must publish only 127.0.0.1:3000")

for name in ("api", "worker", "scheduler"):
    env = (services.get(name) or {}).get("environment") or {}
    if "BACKEND_DATABASE_URL" not in str(env.get("DATABASE_URL", "")):
        problems.append(f"{name} does not use the app-scoped BACKEND_DATABASE_URL")
checks.append("api/worker/scheduler use the app-scoped connection")

for infra in ("postgres", "redis"):
    if (services.get(infra) or {}).get("ports"):
        problems.append(f"{infra} publishes a host port")

pg = services["postgres"]
pg_vols = " ".join(pg.get("volumes") or [])
if "postgres-init.sh" not in pg_vols:
    problems.append("postgres does not mount the role/schema bootstrap script")
pg_env = " ".join(pg.get("environment") or {})
for key in ("POSTGRES_MIGRATE_USER", "POSTGRES_APP_USER", "POSTGRES_AUTH_USER"):
    if key not in pg_env:
        problems.append(f"postgres bootstrap env is missing {key}")
checks.append("postgres mounts least-privilege role bootstrap")

core = services.get("migrate-core")
if core is None:
    problems.append("no migrate-core one-shot job")
else:
    if "data" not in (core.get("networks") or []):
        problems.append("migrate-core is not on the data network")
    if core.get("profiles") != ["migrate"]:
        problems.append("migrate-core must only run under the migrate profile (not on `up`)")
    if core.get("restart") != "no":
        problems.append("migrate-core must not restart")
    if core.get("image") != services["api"].get("image"):
        problems.append("migrate-core must use the same approved API image reference")
    env = core.get("environment") or {}
    if "BACKEND_MIGRATION_DATABASE_URL" not in str(env.get("DATABASE_URL", "")):
        problems.append("migrate-core does not use the migrate-role connection")
    checks.append("migrate-core runs Alembic as the migrate role")

job = services.get("migrate-auth")
if job is None:
    problems.append("no migrate-auth one-shot job")
else:
    if "data" not in (job.get("networks") or []):
        problems.append("migrate-auth is not on the data network")
    if job.get("profiles") != ["migrate"]:
        problems.append("migrate-auth must only run under the migrate profile (not on `up`)")
    if job.get("restart") != "no":
        problems.append("migrate-auth must not restart")
    if job.get("image") != fe.get("image"):
        problems.append("migrate-auth must use the same approved frontend image reference")
    body = " ".join(job.get("command") or [])
    if "verify-prisma-target.mjs" not in body:
        problems.append("migrate-auth does not run the Prisma target verifier")
    if "migrate deploy" not in body:
        problems.append("migrate-auth does not run prisma migrate deploy")
    if body.index("verify-prisma-target.mjs") > body.index("migrate deploy"):
        problems.append("the verifier runs AFTER the migration")
    if not (job.get("depends_on") or {}).get("postgres"):
        problems.append("migrate-auth does not wait for postgres")
    env = job.get("environment") or {}
    if "AUTH_MIGRATION_DATABASE_URL" not in str(env.get("DATABASE_URL", "")):
        problems.append("migrate-auth does not use the migrate-role auth connection")
    checks.append("migrate-auth verifies then migrates as the migrate role")

if "run --rm" not in deploy or "migrate-auth" not in deploy:
    problems.append("deploy.sh does not invoke the migrate-auth job")
if "migrate-core" not in deploy or "--profile migrate" not in deploy:
    problems.append("deploy.sh does not invoke the migrate-core job under the migrate profile")
if "bootstrap-target-marker.sh" not in deploy:
    problems.append("deploy.sh does not bootstrap the migration target marker")
if "prisma_status" not in deploy:
    problems.append("deploy.sh does not propagate the Prisma failure exit status")
if "deployment aborted" not in deploy:
    problems.append("deploy.sh does not abort the deployment on a Prisma failure")
grant_script = open(sys.argv[3]).read() if len(sys.argv) > 3 else ""
if "grant-runtime-auth-access.sh" not in deploy:
    problems.append("deploy.sh does not grant the app role its scoped auth.\"user\" access after auth migration")
if 'GRANT SELECT (id, credits, "emailVerified")' not in grant_script or "GRANT UPDATE (credits)" not in grant_script:
    problems.append("grant script does not use column-scoped grants on auth.\"user\"")
if "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA auth TO" in grant_script:
    problems.append("grant script over-grants the app role across the auth schema")
checks.append("deploy.sh bootstraps the marker, propagates failures, and grants scoped auth.\"user\" access")

if problems:
    for p in problems:
        print("FAIL", p)
    raise SystemExit(1)
for c in checks:
    print("PASS ", c)
PY
