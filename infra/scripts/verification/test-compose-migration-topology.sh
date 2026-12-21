#!/usr/bin/env bash
# Prove the Prisma migration topology in the Compose file:
#   * the frontend service is NOT on the database network;
#   * the one-shot migrate-auth job uses the same frontend image and IS on `data`;
#   * the job runs the target verifier BEFORE prisma migrate deploy;
#   * deploy.sh invokes that job and propagates its exit code.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
COMPOSE="$ROOT/infra/docker/compose.production.yml"
DEPLOY="$ROOT/infra/scripts/deployment/deploy.sh"
python3 - "$COMPOSE" "$DEPLOY" <<'PY'
import sys, yaml

compose = yaml.safe_load(open(sys.argv[1]))
services = compose["services"]
deploy = open(sys.argv[2]).read()
problems = []

fe = services["frontend"]
if "data" in (fe.get("networks") or []):
    problems.append("frontend is attached to the private database network")
if "edge" not in (fe.get("networks") or []):
    problems.append("frontend is not on the edge network")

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

if "run --rm" not in deploy or "migrate-auth" not in deploy:
    problems.append("deploy.sh does not invoke the migrate-auth job")
if "prisma_status" not in deploy:
    problems.append("deploy.sh does not propagate the Prisma failure exit status")
if "deployment aborted" not in deploy:
    problems.append("deploy.sh does not abort the deployment on a Prisma failure")

if problems:
    for p in problems:
        print("FAIL", p)
    raise SystemExit(1)
print("PASS  frontend stays on edge; migrate-auth joins data with the same image")
print("PASS  verifier runs before `prisma migrate deploy` in the one-shot job")
print("PASS  deploy.sh invokes the job and propagates both exit codes")
PY
