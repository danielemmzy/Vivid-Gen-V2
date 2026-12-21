#!/usr/bin/env bash
# Focused controls for the single authoritative Prisma execution (verify -> migrate)
# and for the identity values being passed explicitly rather than inherited.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
COMPOSE="$ROOT/infra/docker/compose.production.yml"
DEPLOY="$ROOT/infra/scripts/deployment/deploy.sh"

python3 - "$COMPOSE" "$DEPLOY" <<'PY'
import re, sys, yaml

compose = yaml.safe_load(open(sys.argv[1]))
deploy = open(sys.argv[2]).read()
problems, checks = [], []

job = compose["services"]["migrate-auth"]
body = "\n".join(job.get("command") or [])

# 1. verify -> migrate ordering inside the SAME job
if "verify-prisma-target.mjs" not in body or "migrate deploy" not in body:
    problems.append("migrate-auth must run the verifier and migrate deploy")
elif body.index("verify-prisma-target.mjs") > body.index("migrate deploy"):
    problems.append("verifier runs after migrate deploy")
else:
    checks.append("verify runs before migrate inside one job")

# 2. the verifier must be reachable by Node module resolution
mounts = job.get("volumes") or []
if not any("/app/verify" in m for m in mounts):
    problems.append("verifier is not mounted under /app, so @prisma/client will not resolve")
else:
    checks.append("verifier mounted at /app/verify (node_modules resolvable)")

# 3. exactly one Prisma invocation, and it carries the identity explicitly
runs = re.findall(r"run --rm[^\n]*\\\n(?:[^\n]*\\\n)*?[^\n]*migrate-auth[^\n]*", deploy)
if len(re.findall(r"migrate-auth", deploy)) != 1:
    problems.append("deploy.sh must invoke migrate-auth exactly once")
else:
    block = deploy[deploy.index("migrate-auth") - 500 : deploy.index("migrate-auth") + 200]
    for var in ("MIGRATION_TARGET_ENV", "MIGRATION_TARGET_INSTANCE_ID"):
        if var not in block:
            problems.append(f"{var} is not passed explicitly to the migration job")
    if not any(var in block for var in ("MIGRATION_TARGET_ENV",)):
        problems.append("migration environment is not explicit")
    else:
        checks.append("migration env + run-instance identity passed explicitly")

# 4. failure must abort the deployment
if "prisma_status" not in deploy or "exit 1" not in deploy:
    problems.append("deploy.sh does not abort on Prisma failure")
else:
    checks.append("Prisma failure aborts the deployment")

if problems:
    for p in problems:
        print("FAIL", p)
    raise SystemExit(1)
for c in checks:
    print("PASS ", c)
PY
