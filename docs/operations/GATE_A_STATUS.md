# Gate A status — Milestone A closure

Worktree `../vg-devops-infra`, branch `feat/devops-production-infrastructure`.
Functional acceptance branch untouched (`codex/performance-integration-clean`).

| Capability | Disposition | Evidence |
| --- | --- | --- |
| Terraform structure (bootstrap, 3 modules, 2 environments) | Implemented | source |
| IAM policy documents | Implemented, JSON parsed | `policies/*.json` |
| Provider dependency lockfiles | **Not committed** — requires `terraform init` with network | blocked: no Terraform on host |
| `terraform fmt` / `init -backend=false` / `validate` | **Not executed here** — Terraform is not installed and installation is out of scope on the shared VPS | CI job `terraform` runs them |
| TFLint / Trivy IaC / gitleaks / shellcheck | **Not executed here** — not installed | CI job `lint-and-security` |
| Production Compose (6 real services) | Implemented, YAML parsed, commands verified against real entry points | `infra/docker/compose.production.yml` |
| All-service readiness | Implemented + **executed negative control** (exited API refused while postgres healthy) | `wait-for-ready.sh`, `test-readiness-refusal.sh` |
| Migration sequence (Alembic → Prisma, target identity) | Implemented | `deploy.sh` |
| Release manifest gate | Implemented + **executed refusal** (template rejected, exit 1) | `verify-release-manifest.py` |
| Backup / restore / rollback scripts | Implemented, `bash -n` clean | `infra/scripts/*` |
| Environment isolation policy matrix | Documented + statically validated; **AWS enforcement unverified** | `infra/terraform/ENVIRONMENT_ISOLATION.md` |
| GitHub Actions execution | **Not executed** — needs the repository owner to push/approve a run of `infrastructure-ci` on this branch | workflow file is dispatchable |
| Any cloud resource created | **None** | no credentials used |

## Exact owner actions to close the two external gaps

1. Push/allow the workflow: the branch already contains
   `.github/workflows/infrastructure-ci.yml` with `push` + `workflow_dispatch`
   triggers. Owner action: enable Actions for the repository (if disabled) and
   run `infrastructure-ci` on `feat/devops-production-infrastructure`
   (`gh workflow run infrastructure-ci --ref feat/devops-production-infrastructure`).
   Expected jobs: `terraform` (fmt/init/validate) and `lint-and-security`
   (TFLint, Trivy, gitleaks, shellcheck, compose config).
   The first successful run also produces the provider lockfiles as an artifact
   that must be committed.
2. Approve the practice AWS account and a dedicated practice bucket name before
   Milestone B, and decide whether CloudFront creation is authorized (cost).

## Milestone B (after Gate A clearance)

1. Build `backend/Dockerfile` and `frontend/Dockerfile` images, record digests.
2. Populate `infra/release/release-manifest.json` from the real digests
   (`status: approved`), matching `runtime.env`.
3. `bash infra/scripts/preflight/preflight.sh` (read-only).
4. `EXPECTED_SHA=<sha> bash infra/scripts/deployment/deploy.sh` — must print
   `ALL SERVICES READY: postgres redis api frontend healthy, worker scheduler running`.
5. Synthetic sign-in → one contained job → read the persisted row through the API.
6. `TARGET_API_IMAGE/… bash infra/scripts/rollback/rollback.sh` with the previous
   digests → verify health.
7. `bash infra/scripts/backup/backup.sh` → `restore.sh` into
   `TARGET_DB=vividgen_restore_check` → verify row counts and a read through the app.

Application rollback never reverses a migration; if the last deploy contained a
destructive migration, use forward repair (see `docs/operations/MIGRATION_RUNBOOK.md`).
