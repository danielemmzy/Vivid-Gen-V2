# Hermes final closure continuation

## Latest steering — hybrid acceptance / Kevin review of 75bb084

- Previous implementation and sanitized evidence are now published: `75bb084cfa95dec7e9b51b5fb678b8bc2a9fe02d`; exact remote SHA verified. Its 636/95/typecheck/FFmpeg evidence remains candidate-bound, not full acceptance.
- Product Owner selected VPS implementation + lightweight focused tests, existing Windows PC for Docker/database/worker/build/browser acceptance. NO Docker/Podman installation, production build retry, native provisioning, deletions, swap changes or unrelated process termination on this VPS.
- Kevin accepted bounded VG-UI-006; preserve it alongside VG-FIN-003 and VG-SEC-001. New priorities: VG-OPS-002 per-record refund rollback/fairness; VG-ADM-006 uncertain remote cancellation must not be blindly repeated; VG-FIN-007 definitive pre-admission refusal must unlock Dubbing correction while uncertainty retains identity.
- Targeted read-only inspection found PostgreSQL 16.16 (`/usr/lib/postgresql/16/bin/{postgres,initdb,pg_ctl}`), Python 3.12.3, Node 22.23.5, cached Playwright 1.65.0 Chromium headless shell with no missing linked libraries, and bundled FFmpeg/FFprobe. Redis server absent from PATH and inspected tool/cache roots. Bubblewrap network probe failed `RTM_NEWADDR: Operation not permitted`; unshare UID mapping also refused. Native containment is NOT established and will not be weakened to proceed.
- RAM availability varied 2.2–2.5 GiB during inspection; 4 GiB swap full; 12 GiB disk available. Read-only sizes: npm cache 815 MiB, uv cache 1001 MiB, browser cache 700 MiB, Hermes scratch 2.7 GiB, Vivid node_modules 1.4 GiB, partial .next 80 KiB. No deletion performed. Owner-review opportunities only: identify obsolete cache versions/artifacts and idle preview servers; do not terminate agents, remove worktrees or discard evidence/dependencies automatically. Partial .next recovery is negligible.
- VG-MED-001 / VG-GEN-002 acquisition slice: `_download` now enforces the existing byte cap while streaming, rejects contradictory/invalid declared sizes, requires HTTPS/identity encoding, removes only its own partial file, preserves existing destinations, and limits local reads to packaged fake fixtures in test/development. HTTP errors are sanitized before finalizer logging. No migration or external effects.
- RED: oversize stream first failed to raise; declared-size and unrestricted-local-read controls then failed as expected. GREEN: `cd backend; /home/developer/.hermes/cache/scratch/vivid-closure-venv/bin/python -m pytest tests/test_generation_acquisition.py tests/test_generation_output_validation.py -q --tb=short` — exit 0, 17 passed. Raw log `/home/developer/.hermes/cache/scratch/vivid-acquisition-verified.log`. Full adoption/publication/recovery acceptance remains open.
- Exact next action after publishing this slice: add the VG-OPS-002 invalid-then-valid sweep regression and isolate settlement transactions without expiring the remaining page; then cancellation uncertainty and Dubbing definitive refusal. Prepare the PC runner for independent review before any writing execution. Do not execute unsafe legacy browser SQL.

The older continuation below is retained as historical detail; the hybrid selection and latest Kevin dispositions above supersede its native-runtime/build suggestions.

## Current candidate and scope

- Branch: `codex/performance-integration-clean`.
- Tested source / recorded HEAD: `7f10af2975d8a20c6ce8e6e1ff934e1645fceef9`; working tree was clean during the candidate-bound unit/type runs. Subsequent checkpoint/evidence commit is documentation only; inspect `git rev-parse HEAD` rather than restarting from the old handover.
- Campaign base: `442dc82efceaefc5c4aaa266d268751d2b742221`, fetched remote matched at start. First correction `cf8e2d352a724cd49c3cb2459eb01d126b1e6b00` was pushed and remote-verified. Final checkpoint push is the next publication action.
- Sole engineer; no subagents. No database access/migrations, infrastructure provisioning, live provider/storage/payment/email effects, or InvoiAI changes. Product closure is INCOMPLETE; this is an intermediate producer candidate, not final release acceptance.

## Completed corrections / modified files

Exact source/test/lockfile hashes and migration inventory: `docs/audits/evidence/hermes-2026-12-20/manifest.json`. Raw execution logs are beside it. No generated Prisma client changes or binaries are included.

- `cf8e2d3`: VG-OPS-001 terminal parent replay through maintained dispatch recovery, without provider re-execution; completion marker commits after handoff and is hidden from the API. Exception path uses scalar task ID after rollback.
- `cf8e2d3`: VG-FIN-006 required production refund mirror fails on missing budget or contradictory amount/budget/owner; standalone generations remain exempt.
- `cf8e2d3`: VG-ADM-006 persisted known-request cancellation automatically re-admits through the existing stable ARQ identity after admin commit. Required provider reconciliation remains fail-closed; confirmed cancellation outcomes are not re-admitted.
- `7f10af2`: VG-FIN-007 Dubbing reload restores the account-scoped validated upload, immutable intent and key; changed intent cannot silently replace unresolved work. Real one-reservation browser acceptance is outstanding.
- `7f10af2`: VG-UI-007 stale article response/error/loading completion cannot attach to a newer URL/revision; submission uses the reviewed source identity.
- `7f10af2`: VG-UI-005 stable `(created_at,id)` project seek, owner/filter-bound cursor, cursor/offset refusal, frontend continuation and single-flight reads. Legacy offsets remain supported with their old live-mutation semantics.
- `7f10af2`: VG-UI-006 incomplete generation-page processing metric explicitly says `Processing (recent)`; counts use actual `has_more`, not an assumed page threshold. This does not complete account aggregate T06.
- Repaired inherited test defects: literal `\n` syntax garbage in recovery cursor test; stale queue-volume patch of removed CreditService; leadership test sampling after takeover instead of at acquisition. Meaningful assertions preserved.
- Added strict recovered PostgreSQL/Redis/registered-worker interruption regressions for terminal voice propagation, admin cancellation recovery, composed scheduler refund/mirror rejection and two-session project continuation. COMPILED ONLY; NOT EXECUTED.

## Actual verification

Python environment: `/home/developer/.hermes/cache/scratch/vivid-closure-venv` (Python 3.12.3). Node 22.23.5. Dependency installation used npm 11.6.2 with lifecycle scripts disabled; explicit Prisma generation used a disabled loopback database endpoint, no migration. Task-generated tracked files were restored by exact path; Linux engine cache moved to scratch.

- From `backend`: `python -m pytest tests --ignore=tests/integration --ignore=tests/integration_recovered -q --tb=short --junitxml=/home/developer/.hermes/cache/scratch/vivid-final-backend-unit.xml` — exit 0, 636 passed, 0 skipped. Both database trees EXCLUDED; not the complete mandatory backend suite. Includes five existing real-FFmpeg media tests.
- From `frontend`: `npm run test:unit` — exit 0, 95 passed, 0 skipped.
- `npm run typecheck` — exit 0.
- Changed frontend ESLint — exit 0, one inherited no-img-element warning. Exact command/log in evidence. Ruff differential against campaign base has no introduced diagnostics after import fixes; existing full-repository lint debt remains.
- New/changed integration modules compile. `git diff --check` passed.
- Backend/Frontend RED logs for the new behaviors remain in `/home/developer/.hermes/cache/scratch/vivid-*-red.log`; all are producer unit evidence, not runtime acceptance.
- Actual production build reached optimized compilation but exited 143 in own systemd scope capped at 1 GiB, zero swap and one CPU. `run-r87b9ebdf69e5403b8264eb4223e781b8.scope`: `Result=oom-kill`, `MemoryMax=1073741824`. BUILD FAILED. No other application's process was stopped.
- Source Alembic head: `0027_scheduler_recovery_checkpoint`; Prisma auth migration inventory is hashed in evidence. No database migration state was inspected.

## Blockers / owner inputs

- No Docker/Podman/socket or noninteractive sudo. Initial 4 CPUs / 7.8 GiB RAM / effectively full 4 GiB swap / 14 GiB free disk; latest pre-build check had 1.6 GiB RAM available and 12 GiB free disk. Do not raise build memory into unsafe shared-host usage or stop unrelated workloads.
- Consolidated owner-input and infrastructure proposal is in the existing closure register. The approval question TIMED OUT; no authorization inferred. Operator must approve/provide engine/runtime, shared-host impact review, resource headroom and fresh synthetic migration authority. No paid VPS or unrestricted MCP/root access.
- Before browser execution, implement positive internal topology proof and repair legacy SQL fixtures: `frontend/e2e/library.spec.ts` still uses hardcoded `postgres` / `vividgen` and interpolated SQL. Never execute it as-is. Preserve host preflight.
- Production numeric/business inputs remain as already enumerated in the register; PD-01–109 policies are not reopened. Configurable contracts can proceed using contained synthetic values.

## Kevin / ticket and screen state

- Latest supplied Kevin review: December 19, 2026 19:00 Africa/Lagos, candidate `442dc82`.
- Preserve independent bounded closure of VG-FIN-003 and VG-SEC-001. VG-ADM-005 current-attempt binding is source-verified; candidate-bound execution remains.
- No new Kevin acceptance. VG-OPS-001, VG-FIN-006 and VG-ADM-006 remain CORRECTION REPORTED with real interruption/ledger execution pending. Other findings retain existing open/blocked dispositions.
- Six-group map covers exactly 35 existing V2 IDs, no gaps/invented IDs. GitHub readback: 23 open/10 closed; none changed. Closed #23–32 slices stay closed; open performance parents are not assumed complete.
- Four optional branch tips remain patch-unique and unmerged: d3ca5b8, 21fb62c, 045bd19, e3aaf02. Do not blindly merge; Delta WIP test was not executed.
- Original checklist: 58 unique artifacts, 35 launch scope; 1 source-level Complete, 27 In progress, 4 Backend blocked, 3 Product decision blocked, 23 excluded. NO new browser or independent screen acceptance.

## Exact continuation

1. Verify checkpoint/evidence push and exact remote SHA; do not repeat historical audit or source corrections.
2. Next independent implementation: inspect `backend/app/jobs/generation.py:386–399` (`_download_to_file`) and callers plus existing `settings.max_upload_bytes` / `stock_asset_max_bytes`; add a RED bounded-streaming acquisition regression before changing code. Current finalizer download has no byte counter. A download bound alone does not close full VG-MED-001 identity/publication requirements.
3. Continue remaining generation/financial, configurable commercial, quota/trash/publication, editor/export, frontend/auth/performance/operational work from the six-group register. Infrastructure approval does NOT block all source work.
4. After approved runtime identity/migrations/preflight: run new recovered interruption/refund/project tests, then sign-in → project create → reopen with persisted readback, followed by consolidated journeys A–H and the complete mandatory suites.
5. Product defects and missing verification remain. No final frozen release, completed product/performance ticket, production readiness, deployment or new independent acceptance is claimed.
