# Vivid Gen V2 — Windows PC Acceptance Runbook

Purpose: execute the mandatory composed acceptance run against a frozen, clean, published candidate on the dedicated Windows PC. Nothing in this runbook authorises deployment, a merge to `main`, or live customer/provider/payment effects.

Do not run this on the shared VPS (no Docker/Podman there, and a production build is forbidden there).

## 1. Preconditions (PC)

| Requirement | Check |
|---|---|
| Docker Desktop or a Docker engine with Compose v2 | `docker version`, `docker compose version` |
| Python 3.10+ | `python --version` |
| Node 18+ / npm | `node --version`, `npm --version` |
| Git | `git --version` |
| PowerShell 5.1+ | `$PSVersionTable.PSVersion` |
| Frontend deps installed | `frontend/node_modules` exists (`npm ci` if not) |
| Playwright Chromium | `cd frontend; npx playwright install chromium` |
| Ports 55432, 56479, 58001, 13001 free | `netstat -ano | findstr "55432 56479 58001 13001"` (no rows) |
| No existing project containers/volumes/network | `docker ps -a --filter name=vividgen`, `docker volume ls`, `docker network ls` |

The launcher is fail-closed: it refuses pre-existing `vividgen-p*` project containers, volumes, network, and reserved ports, and refuses a dirty worktree or a HEAD that is not the published branch tip.

## 2. Freeze and publish the candidate

```powershell
cd C:\Users\SAMSUNG\Documents\Vivid-Gen-V2
git fetch origin
git switch codex/performance-integration-clean
git pull --ff-only origin codex/performance-integration-clean
git status --short           # must print nothing
git rev-parse HEAD           # record this SHA as the candidate
git ls-remote origin refs/heads/codex/performance-integration-clean   # must match the SHA above
```

Do not proceed if `git status --short` prints anything, or if the two SHAs differ.

## 3. Run the acceptance launcher

```powershell
cd C:\Users\SAMSUNG\Documents\Vivid-Gen-V2
powershell -ExecutionPolicy Bypass -File .\backend\scripts\run_pc_acceptance.ps1
```

Useful variants:

```powershell
# keep the isolated runtime running for inspection (evidence still written)
powershell -ExecutionPolicy Bypass -File .\backend\scripts\run_pc_acceptance.ps1 -KeepRuntime

# migrations, live identity checks and backend suites only (no browser journey)
powershell -ExecutionPolicy Bypass -File .\backend\scripts\run_pc_acceptance.ps1 -SkipBrowser

# write evidence somewhere other than %TEMP%\vividgen-pc-acceptance
powershell -ExecutionPolicy Bypass -File .\backend\scripts\run_pc_acceptance.ps1 -EvidenceRoot D:\vivid-evidence
```

## 4. What the launcher must do (and what proves it)

Phases in order; each writes sanitised output to the evidence directory:

1. **Candidate identity** — clean worktree, HEAD equals the published branch tip, tool versions; the SHA is recorded in the summary.
2. **Refusal checks** — pre-existing project containers/volumes/network and reserved ports.
3. **Generated credentials** — ignored `backend/.env.pc-test` with distinct random secrets and one generated instance UUID; host `VIVIDGEN_TEST_*` values are overridden in-process and restored afterwards.
4. **Compose validation and image builds** — pinned Python 3.12 test/API/worker image, production-mode Next.js builder/runner image.
5. **PostgreSQL + Redis start** — dedicated volumes, internal network, loopback-only bindings `127.0.0.1:55432/56479/58001/13001`.
6. **Role and migration authority** — non-superuser `vividgen_migrate` / `vividgen_app`; Alembic `upgrade head` and Prisma `migrate deploy` as the migrate role; readbacks for owner, privileges, Alembic head, and `auth._prisma_migrations`.
7. **Live isolation verification** — `backend/scripts/verify_isolated_test_runtime.py` plus the frontend `/api/test-isolation` identity check against the generated instance UUID.
8. **Backend recovered + integration suites** (`tests/integration_recovered`, `tests/integration`, the focused regression files) inside the isolated runner container, with asserted accounting: zero passed or any skipped/failed/error runs fail the phase.
9. **Backend unit suite** (`tests` excluding both integration trees) in the same container — the complete maintained inventory, not a subset — with the same asserted accounting.
10. **Seed + host Playwright** — namespaced editor fixture, then `npm run test:e2e -- --reporter=json`; the launcher parses `playwright-report.json` and refuses a verdict when nothing passed, anything was skipped or flaky, an unexpected result occurred, or a mandatory spec (`editor.spec.ts`, `library.spec.ts`) is missing from the report.
11. **Evidence + cleanup** — `runner.log`, `playwright-report.json` and `summary.json` (candidate SHA, per-phase results, `test_accounting`, `browser_verdict`, `verdict`, `mandatory_complete`); only this project's containers/network are removed (volumes preserved; `-KeepRuntime` keeps everything).

## 5. Evidence to hand to Kevin

From the printed `Evidence directory:` path:

- `summary.json` — candidate SHA, per-phase exit codes, final status.
- `runner.log` — ordered phase log, migration/identity readbacks, sanitised failures.

Attach both, plus the candidate SHA and `git ls-remote` output.

## 6. Expected output

The last lines of `runner.log` look like:

```
PHASE cleanup
Acceptance runner completed successfully
```

`summary.json` reports `"status": "passed"`, `"verdict": "complete"`,
`"mandatory_complete": true`, a non-empty phase list, per-cohort
`test_accounting` (all `skipped`/`failed`/`errors` equal to 0) and a
`browser_verdict`. Exit code `0`.

A run started with `-SkipBrowser` is deliberately **not** acceptance: it exits
with code `2` and writes `"status": "partial"`, `"verdict": "partial"`,
`"mandatory_complete": false`. Never present a partial run as a composed
verdict.

| Exit code | Meaning |
|---|---|
| `0` | Every mandatory cohort executed with asserted accounting. |
| `1` | A phase failed, or accounting found skipped/failed/flaky/zero-test coverage. |
| `2` | Diagnostic run (`-SkipBrowser`): valid evidence for what ran, explicitly not acceptance. |

## 7. Failure handling

| Symptom | Meaning / action |
|---|---|
| `working tree is not clean` / `HEAD does not match the published tip` | Freeze step was not completed. Commit and push, or check out the published tip. Do not force the launcher past this. |
| `pre-existing project containers/volumes/network` | Inspect with `docker ps -a --filter name=vividgen` and remove only Vivid-owned leftovers (`docker compose -p <project> down`), never `docker system prune`. |
| Port already bound | Stop the conflicting process; do not remap the approved loopback ports. |
| Migration readback mismatch | Do not retry blindly. Capture `runner.log`, the Alembic/Prisma output and role privileges; report to the Lead Architect. Never reset or drop the database. |
| Image build fails | Capture the failing stage output. Do not change Dockerfiles during the run; fix forward in source and re-freeze the candidate. |
| Playwright journey fails | Capture the trace/screenshot the runner keeps, plus `runner.log` and `playwright-report.json`. A visual or selector failure is a real finding, not a flake to retry silently (one retry is acceptable only for a documented network-idle timeout). |
| `Playwright skipped N test(s)` / `reported N flaky test(s)` | Treated as a failed verdict on purpose: a skipped or flaky mandatory journey is unresolved coverage, not a pass. Investigate before re-running. |
| `reported no passing tests` / `no passing tests` (pytest) | The harness ran the wrong inventory. Do not record the run; fix the invocation. |
| Backend suite fails | The failing test names are in `runner.log`; treat as a real defect against that candidate SHA. |

## 8. Boundaries

- Do not authorise database-writing PC execution before Kevin clears the launcher.
- Never point the launcher at a development or production database; it generates its own isolated instance and refuses foreign identities.
- Do not merge to `main`, deploy, or enable paid provider/payment effects on the strength of this run alone.
