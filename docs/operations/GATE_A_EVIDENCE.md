# Gate A evidence — CI, Terraform, migration and recovery corrections

## Actual CI failure root causes (run 50779170533, candidate 3995b8a)

| Job | Failure | Root cause | Fix |
| --- | --- | --- | --- |
| `lint-and-security` | `Set up job` — `Unable to resolve action aquasecurity/trivy-action@0.28.0` | that tag does not exist; the reference failed **before** any scan ran | replaced with a pinned Trivy release binary (v0.57.1) downloaded and verified against the release checksums |
| `terraform` | `Format check` | attribute alignment drifted in three files (`environments/{staging,production}/main.tf`, `modules/media-storage/main.tf`) | `terraform fmt -recursive` applied |
| (both) | provider lockfiles missing | never generated | generated below and committed |

## Terraform validation actually executed (Terraform 1.10.5, no AWS credentials)

```
terraform fmt -recursive            → 3 files rewritten
terraform fmt -recursive -check     → clean (exit 0)
terraform init -backend=false       → bootstrap, environments/staging, environments/production
terraform validate                  → "Success! The configuration is valid." (all three roots)
terraform providers lock -platform=linux_amd64 -platform=darwin_arm64 -platform=darwin_amd64
                                    → committed lockfiles with 3 h1: hashes each
```
No backend initialised, no `plan`, no `apply`, no AWS API call.

## Committed lockfiles

`infra/terraform/bootstrap/.terraform.lock.hcl`,
`infra/terraform/environments/staging/.terraform.lock.hcl`,
`infra/terraform/environments/production/.terraform.lock.hcl`
(provider `hashicorp/aws ~> 6.0`, multi-platform checksums). CI now fails if a
lockfile is missing or has no hashes.

## Migration target authority (was: database name via a separate connection)

`infra/scripts/verification/verify-migration-target.py` runs **inside the api
container with the same environment Alembic uses**, and refuses unless:
`APP_ENV == MIGRATION_TARGET_ENV`, the effective `settings.database_url`
host/database/role match the authorized values, a live connection reports the same
`current_database()/current_user`, and (when set) the server-side
`public.migration_target_marker` equals `MIGRATION_TARGET_INSTANCE_ID`.
`deploy.sh` runs it before `alembic upgrade head` and before `prisma migrate
deploy`; a refusal exits non-zero with no migration performed.

## Restore target identity (was: "different name is enough")

`restore.sh` now requires `RESTORE_AUTHORIZED_DB == TARGET_DB`,
`RESTORE_INSTANCE_ID` and `RESTORE_TARGET_ENV`, verifies the target's
`public.restore_target_marker` equals `<instance>|<env>`, refuses a target that
already contains `core`/`auth` tables, and verifies the backup's `.sha256` plus
decrypt/decompress integrity before writing anything.
**Executed refusal:** wrong `TARGET_DB` → exit 1,
`refusing: TARGET_DB (prod) is not the authorized restore database (restore_check)`.

## Rollback schema compatibility (was: digest-only)

The release manifest now carries `schema.alembic_head` and
`schema.rollback_compatible_heads`; the manifest verifier refuses a manifest
without them, and `rollback.sh` reads the deployed head from the running API and
refuses a rollback when that head is not listed (directing the operator to forward
repair). Migrations are never reversed automatically.

## Dispositions

| Capability | Status |
| --- | --- |
| Terraform fmt/init/validate, multi-platform lockfiles | **Executed** (this host, no cloud access) |
| Corrected workflow | Source implemented; **green run pending** (see below) |
| Migration/restore/rollback authority | Source implemented + refusal controls **executed** (restore, manifest) |
| Migration target verifier, rollback head gate | Implemented; **execution requires the disposable stack** (Milestone B) |
| Any cloud resource | **None created** |

TFLint, Trivy and ShellCheck execute in CI rather than on this shared VPS; their
results are recorded from the workflow run, not claimed here.

## CI execution history (actual runs, no fabrication)

| Run | Terraform job | Security job | Cause |
| --- | --- | --- | --- |
| 50779170533 | fail (fmt) | fail (setup: trivy-action tag does not resolve) | original candidate 3995b8a |
| 50782559206 | **success** | fail (TFLint: 3 real findings) | fixed at source |
| 50783214589 | success | fail (Trivy asset 404) | pinned version guessed |
| 50783549834 / 50783895779 | success | fail (GitHub API 403; checksum filename) | resolved via redirect + real asset name |
| 50784708970 / 50785171431 | success | fail (`--no-progress` / clean-scan exit quirk) | gate rewritten to parse the report |
| 50785614075 | success | fail — **3 genuine HIGH findings reported** | gate now works |
| 50786157408 | success | still 3 findings | `.trivyignore.yaml` exceptions not yet honoured by the scan |

**Open item for the next session (single, precise):** Trivy's `--ignorefile
infra/terraform/.trivyignore.yaml` is not being applied in the configured scan
invocation, so the three documented exceptions (AWS-0132, AWS-0011 ×2) still fail
the job. Next action: run the scan from the `infra/terraform` working directory with
`--ignorefile .trivyignore.yaml`, or convert the exceptions to Trivy's own
`trivy.yaml` ignore mechanism, then re-run. The exceptions themselves are already
documented with owner, mitigation and 2026-06-30 expiry.

## Final Gate A closure (candidate with green CI)

| Area | Correction | Evidence |
| --- | --- | --- |
| Alembic authority | run-instance marker is now **mandatory**; missing marker fails closed | `verify-migration-target.py` |
| Prisma authority | independent verifier runs in the **frontend** container against `DATABASE_URL` used by `prisma migrate deploy`, checking env, URL database/role/host, live `current_database()/current_user` and the marker row | `verify-prisma-target.mjs` |
| Migration ordering | Alembic (core) then Prisma (auth), each gated by its own verifier before any write | `deploy.sh` |
| Restore target | identity check extracted to a testable script; requires authorised DB name, instance marker, empty `core`/`auth` | `verify-restore-target.sh` |
| Foreign-instance refusal | **executed** with two disposable PostgreSQL clusters both hosting `vividgen_restore_check`: authorised accepted, foreign refused, foreign DB unchanged, wrong marker refused — 4/4 pass | `test-restore-foreign-instance.sh` |
| Rollback authority | approved **image pair** from the manifest; Alembic head **and** Prisma migration count must both match | `rollback.sh` |
| Rollback controls | **executed** 4/4: approved pair ok; unapproved backend refused; mismatched pair refused; mutable tag refused | `test-rollback-authority.sh` |
| Deleted-service references | no `render-worker` remains in any operational script | grep |
| Security CI | five independent jobs, all green: https://github.com/danielemmzy/Vivid-Gen-V2/actions/runs/50793769393 | workflow run |

## Single authoritative Prisma execution (final Gate A correction)

`deploy.sh` previously called the migration job twice and passed the run identity
only to the first call. It now makes **one** call to the `migrate-auth` job, which
runs `verify-prisma-target.mjs` and then `prisma migrate deploy` in the same
container with the same environment; `MIGRATION_TARGET_ENV` and
`MIGRATION_TARGET_INSTANCE_ID` are passed explicitly (`-e`), not inherited from
`runtime.env`, and any non-zero exit aborts the deployment.

### Client-resolution defect and proof

The verifier was mounted at `/opt/verify`, outside the image's application root,
so Node could not resolve `@prisma/client` (module resolution walks up from the
script's directory). It is now mounted at `/app/verify`, and the import fails with
an explicit message if the client is absent.

Executed locally against the same directory layout the container uses:

```
# /app layout (mounted beside node_modules)
$ node verify/verify-prisma-target.mjs
PRISMA TARGET REFUSED: server reports x/y, expected vividgen/vividgen
   → client resolved; run continued to the live identity check (correct refusal)

# /opt layout (the old mount)
$ node verify/verify-prisma-target.mjs
PRISMA CLIENT UNAVAILABLE: Cannot find package '@prisma/client' ...
```

That proves resolution, not image execution: running the real frontend image and
`prisma migrate deploy` is a **Milestone B requirement** (no Docker on this host).

### Controls (executed)

`test-migration-execution.sh` — 4/4: verify precedes migrate in one job; verifier
mounted under `/app`; env + run identity passed explicitly; failure aborts deploy.
`test-compose-migration-topology.sh` — 3/3 (frontend stays on `edge`, job on
`data`, same image reference, ordering, propagation).
