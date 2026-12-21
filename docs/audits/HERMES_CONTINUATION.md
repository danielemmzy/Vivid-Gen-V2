# Hermes final closure continuation

## FreePi — final correction gates closed (current)

Recovered tip `6a42c67570ee1fbfd8ab0dd821cf725a8633c48d` (clean, local == origin).

**Archive proof contract (Gate A):** `_real_create` returns the created project
id, not the word "created"; the maintained assertions were corrected accordingly
(`restore_outcome ∈ {restored, conflict}` and `created_id.startswith("proj_")`)
without changing application behaviour. The policy helper no longer asserts a
project cap (PD-77 forbids one); it asserts no auto-archive and untouched
lifecycle statuses.

**Forced acquisition orders (Gate B):** the maintained suite and the executed
proof now hold the owner-scoped advisory lock in a dedicated session, start the
competing real operation, observe that it is still blocked after a bounded wait,
then release and record the outcome — so each order is *proven*, not assumed.
Covered: restore→creation, creation→restore, restore→planning, planning→restore.
Persisted outcomes are read on an independent connection.

**Executed (disposable PostgreSQL 16.16, real services):** 9/9 — blocking proven
in each order, restore observes a creation/activation that committed first
(`conflict`), lifecycle preserved (`generating`), no auto-archive, archived row
still archived after refusal.

**Launcher (awaiting clearance):** run-start time + instance id recorded before any
Docker interaction; `Assert-RunResourceOwnership` proves each container carries
this run's instance id and was created after the run started — executed **before
migrations** and again before application writes. Verdict args now carry both the
collected and executed pytest ID files, and `reconcile_pytest_ids` refuses a run
where any collected mandatory test did not execute (individual-omission control
added). Evidence failures set `status=failed` and can no longer be reported as
acceptance.

**Verification:** backend non-integration **740 passed, 6 skipped**; verdict module
**27 passed**; frontend unchanged (116/24/tsc/ESLint from the previous checkpoint).

**Pending:** Kevin's PC clearance; owner decisions 1–9; composed execution.
Visual acceptance remains deferred, not waived.

## FreePi — final two-gate correction (current)

Recovered tip `0c6c51f`. **Gate A (idempotent restoration):** the no-op restore
branch rolled back and then returned the ORM instance, so the endpoint serialized
expired attributes; it now commits (releases the owner lock, keeps attributes
loaded) and returns success without mutation, without rewriting the lifecycle
status, and without a new conflict when another project became active afterwards.

**Gate B (real production service concurrency):** focused regressions now drive
the real entry points (`MovieService.create_project`, `start_planning_job`,
`unarchive_project`) over independent PostgreSQL connections in both acquisition
orders, plus repeated-restore idempotency, and assert the approved policy (never
more than one in-progress project, no auto-archive, explicit blocker identity).

**Executed now (disposable PostgreSQL 16.16, real services):** 10/10 checks —
restore↔real creation (both orders), restore↔real Director planning (both orders),
policy holds after each race, repeated restore returns success and leaves
`archived_at = NULL` / `status = generating`. Previous 10/10 invariant checks and
the lock-disabled RED control are preserved.

**Launcher (Gate 3, awaiting clearance):** run id + `pytest-collected.txt` inventory
receipt; the tested policy module now enforces (a) mandatory pytest tree presence,
(b) mandatory Playwright spec and project presence, (c) every mandatory receipt
present/readable/owned by this candidate and run with `verdict == complete`.
9 new negative controls (26 total) cover omitted trees, missing specs/projects,
missing/malformed/foreign-candidate/foreign-run/partial receipts.

**Verification:** backend non-integration **739 passed, 6 skipped**; verdict module
**26 passed**; frontend unchanged (116/24/tsc/ESLint from the previous checkpoint,
not re-run).

**Pending:** Kevin's PC clearance; owner decision items 1–9; composed execution.
Visual acceptance remains deferred, not waived.

## FreePi closure — archive authority, Director entry, launcher ownership (current)

Agent: FreePi (sole engineer, no subagents). Branch `codex/performance-integration-clean`.
Recovered tip `e467259419a669fad23d3e9421cf1163acc6e5e9` (clean, local == origin).
**Published successor: `30dd6fd7c47d403e65c2f5ec9cf669a1092eebb7`.**

### Kevin's two archive defects — corrected

1. **Page-limited authority check.** `unarchive_project` inspected the newest 100
   unarchived rows. It now calls `ProjectRepository.find_active_blocker`, an
   unbounded owner-scoped existence query (`status IN active_statuses AND
   archived_at IS NULL AND id != restoring_id`), returning one deterministic
   blocker for the 409 payload.
2. **Non-atomic check/write.** A transaction-scoped `pg_advisory_xact_lock` on the
   owner key (`app.repository.projects.lock_owner_project_slot`) now wraps the
   authority check and the mutation. The same lock is taken by project creation,
   Director planning start and production start/resume, so restore cannot race a
   second restore, a creation or an activation. The blocker identity is read
   before rollback (rollback-expired ORM access previously raised instead of
   returning a clean conflict).

### Executed PostgreSQL evidence (disposable cluster, independent connections)

- Migration `0028_project_archive` applied; 10/10 concurrency/authority checks
  passed: older active project outside the newest page blocks restore; two
  concurrent restores -> exactly one; restore vs creation serialized; restore vs
  activation serialized; lifecycle status preserved; archive idempotent;
  cross-account isolation; active/archived pages disjoint; cursor scope mismatch
  rejected; refused restore leaves state unchanged.
- **Negative control:** the same run with the lock disabled FAILS (both restores
  succeed), so the checks really exercise serialization.
- Durable coverage authored: `tests/integration_recovered/
  test_project_archive_concurrency_recovered.py` (PC lane, pending execution).

### Director entry defect — corrected

`canEdit` (requires a completed shot) gated the Director brief, so a new project
rendered "No scenes yet" with no entry point. Planning authority is now
`canStartDirectorPlan(status, shotCount)` mirroring the backend
`PLANNABLE_STATUSES`; a cancelled project explains that a new plan cannot start.

### PC launcher (still awaiting Kevin's clearance)

- Browser verdict now comes from the tested policy module
  `app/testing/acceptance_verdict.py` (17 negative controls: zero-test, skipped,
  flaky, unexpected, missing/empty/invalid report, missing mandatory spec, CLI
  refusal).
- Cleanup proves ownership: run-created container ids are recorded at startup and
  teardown is refused if any container wearing the project label was not created
  by this run. Cleanup notes record refusal/failure explicitly.

### Verification

Backend non-integration suite: **729 passed, 6 skipped** (FFmpeg absent).
Frontend `test:unit` **116 passed**; `tsc --noEmit` exit 0; changed-file ESLint
clean; launcher brace/paren balance checked statically (no PowerShell here).

### Not executed

Both PostgreSQL integration trees (authored, pending PC), Docker/Compose stack,
registered worker+Redis, Playwright journeys, production Next.js build, live
provider/payment/email/S3 effects, and every current-candidate visual capture
(deferred by the Product Owner, not cancelled).

### Exact next actions

1. Kevin: review this checkpoint (archive authority, Director entry, launcher
   ownership/verdict) and clear database-writing PC execution.
2. PC: `run_pc_acceptance.ps1` on `30dd6fd` (applies 0028, runs the new
   recovered tree including the archive concurrency regressions).
3. Owner: decision-sheet items 1-6 (release) and 7-9 (deploy).

## FreePi functional closure — project archive contract (current)

Agent: FreePi (sole engineer, no subagents). Branch `codex/performance-integration-clean`.
Recovered tip `f4db87134577537e910555ea89cfa318b7e471dc` (clean, local == origin).

### Implemented this slice (PD-77 / PD-78 project archive)

- `0028_project_archive` adds nullable `core.project.archived_at` plus
  `ix_project_user_id_archived_at`. Archive is stored separately from `status`, so
  restoring a project never rewrites its lifecycle state.
- `GET /projects?archived=true|false` is an explicit, owner-scoped page scope; the
  opaque cursor now carries the archive scope (`project:<uid>:archived|active`), so
  an active-page cursor can never continue an archive page (and vice versa).
- `POST /projects/{id}/archive` is idempotent and never changes `status`.
- `POST /projects/{id}/unarchive` is refused with `409 PROJECT_ARCHIVE_CONFLICT`
  while another non-archived project is in `draft|planning|awaiting_approval|
  generating|assembling`, and returns the blocking project id/title. No automatic
  archive of the other project (PD-77).
- Frontend: the approved frame's fourth tab is now the real archive view
  (`Archived` ⇄ `Back to library`), committed atomically with its own rows and
  cursor; archived rows never appear in active pages. The project workspace gains
  Archive/Restore with confirmation and surfaces the 409 rule verbatim.

### Verification (executed)

- Migration applied on a throwaway local PostgreSQL 16.16 cluster: `upgrade head`
  from an empty database reached `0028_project_archive`, `archived_at` exists
  (`timestamp with time zone`, nullable), index present; `downgrade -1` removed the
  column and `upgrade head` restored it. Cluster stopped and removed; no shared
  service touched.
- Backend non-integration suite: **712 passed, 6 skipped** (the 6 skips are the
  existing FFmpeg-dependent media tests; FFmpeg is absent on this host).
- New `tests/test_project_archive.py`: 7 passed. Existing project list/update
  fakes updated for the new column and list signature.
- Frontend: `test:unit` **114 passed**, `test:email` **24 passed**, `tsc --noEmit`
  exit 0, changed-file ESLint clean, `git diff --check` clean.

### Not executed

Both PostgreSQL integration trees, Docker/Compose stack, registered worker+Redis,
Playwright journeys, production Next.js build, all live provider/payment/email/S3
effects, and every current-candidate visual capture.

### Exact next actions

1. Kevin: review the archive contract + launcher accounting changes.
2. PC lane after clearance: `run_pc_acceptance.ps1` on the published SHA (this
   applies `0028` through the migrate role and re-reads owner/privilege/head).
3. Owner: decision sheet items 1-6 (release) and 7-9 (deploy).

## FreePi frame-fidelity + defect checkpoint — V2 closure session (current)

Agent: FreePi (sole engineer, no subagents). Repo `/home/developer/Vivid-Gen-V2`, branch
`codex/performance-integration-clean`. Recovered tip before work: `97619297949f8bacc17f4d309a611904405972b7` (clean tree, local == origin). Published successor SHA is recorded in the closure register after this commit.

### Implemented in this session

| Area | Change | Verification |
| --- | --- | --- |
| VG-UI-005 project filter | `projects-list.tsx` now keeps requested vs applied filter separate: rows + continuation cursor + applied filter commit together only on success, a failed tab reverts (no sticky highlight), the failed selection stays retryable, and a `requestSeq` guard makes rapid tab changes supersede each other so a stale response can never overwrite newer state. `loadMore` is bound to the applied filter. | `tsc --noEmit` exit 0; model/invariant tests; browser journey still pending (PC lane) |
| Project status discovery | `PROJECT_STATUS_TABS` (in `projects-library-model.ts`) exposes all eight backend `ProjectStatus` values plus `all`, one enum per tab; the approved frame's four visible tabs keep their order in the frame's scrolling tab row. The frame's `Archived` tab is not fabricated (no archive status exists). | unit test asserts tab/backend parity (`6 passed`) |
| No-results state | `/projects` is deep-linkable: `?q=` and `?status=` are validated and applied server-side, so the no-results search is a genuine filtered retrieval. `capture.mjs` now asserts the captured state (no-results must not render the empty-account copy) or fails the capture. | capture assertion authored; measurement PENDING (PC lane) |
| Dashboard defects | Projects count no longer prints a paged lower bound as an exact total; "Active production sessions" now only lists active statuses; the generating state has a real in-flight banner (status + elapsed time + indeterminate bar, `aria-valuetext` states that no percentage is reported) instead of an implied progress claim. | `formatElapsed`/`isActiveProject` unit tests (`8 passed`) |
| Editor / timeline frames | Multi-track assembly: fixed V2/V1/A1/A2/A3/SUB track header column, SMPTE-style ruler, one lane per real layer (titles, overlays, audio by kind, captions), playhead across lanes, empty-assembly lane prompt, footer ribbon. Command ribbon gains real transport + timecode. Render panel gains a progress hero and a pipeline stepper driven only by `EditorRenderJob.status`. | `tsc`, ESLint 0 errors, `timeline-model` tests pass |
| Mobile shot detail | Version picker is now the approved sheet: drag handle, shot identity, 4-up real spec tiles (aspect/resolution, duration, version count, shot status), horizontal iteration reel with `Active master`/`Processing`/`Archived`/`Failed` labels and gated `Set as master cut` action. | `tsc`, ESLint clean |
| Brand kit modal | Sectioned workbench sheet (identity, colour palette with pickers, typography/subtitles incl. `caption_style`, saved media rows), cancel/save footer, focus + error handling preserved. `caption_style` is now patchable (optional field, falls back to `minimal`). | `brand-kit-patch` tests (`3 passed`) |
| Billing / ledger | Credit packs use the studio pack composition and keep the gated wording when no price is configured; settlement queue restyled as the operations ledger with mono facts and status chips. No price, currency or amount invented. | `tsc`, ESLint clean |
| Export modal | Export sheet with format options, existing-export list and a disabled primary action naming the missing price/approval (PD-72/73). | `tsc`, ESLint clean |
| PC launcher safety | New asserted accounting: pytest cohorts must report >0 passed and 0 skipped/failed/error; Playwright verdict is parsed from `playwright-report.json` and refuses zero-pass, skipped, flaky, unexpected or missing mandatory specs. `-SkipBrowser` now yields `status/verdict = partial`, `mandatory_complete = false`, exit code `2`. Runbook updated. | static review only — no PowerShell on this VPS; Kevin review still required before any writing execution |

### Executed verification (VPS, this session)

- `frontend: npm run test:unit` → **113 passed, 0 skipped, exit 0** (was 108).
- `frontend: npm run test:email` → **24 passed, exit 0**.
- `frontend: npx tsc --noEmit` → exit 0.
- Changed-file ESLint → 0 errors, 2 inherited warnings (`no-img-element`, `exhaustive-deps`).
- PowerShell brace/paren balance check on the launcher (static); no `pwsh` exists on this host.

### Not executed (unchanged gates)

No Docker/Compose build, no registered worker/Redis run, no `tests/integration`/`tests/integration_recovered` execution, no production Next.js build (forbidden here), no Playwright browser journey, no visual capture/measurement in this session, no live provider/payment/email/S3 effect. **All 35 artifacts remain without a current-candidate visual measurement**; the new compositions are reference-derived source, not measured evidence.

### Exact next actions

1. Kevin: review launcher accounting/verdict changes, then the VG-UI-005 state machine and the new frame compositions.
2. PC lane (after clearance): `run_pc_acceptance.ps1` on this SHA; then `capture.mjs` → `compare.mjs` → `geometry.mjs` → `audit-overflow.mjs` for all 35 artifacts with native-dimension evidence.
3. Owner: `OWNER_DECISION_SHEET.md` items 1–6 (release) and 7–9 (deploy).
4. Remain gated: paid production/export, premium assets, credit top-up, free trial, archive/ownership transfer, workspace defaults.

## FreePi takeover checkpoint — 2026-12-20

Current engineer: **FreePi** (sole engineer; no subagents). Branch `codex/performance-integration-clean`. Inherited published tip `1dca1d8` (OpenCode documentation checkpoint over implementation `2528b82`), verified clean before any change. The inherited dirty Workstream A slice was preserved, corrected where it failed, and published. Detailed dispositions and evidence table: `docs/audits/VG_FINAL_CLOSURE_REGISTER.md` ("Producer checkpoint — FreePi takeover"). Owner inputs: `docs/audits/OWNER_DECISION_SHEET.md`.

### Published in this checkpoint

- `459aa33` terminal generation result adoption (content-addressed validated bytes, durable validated identity before storage I/O, restart adoption, single settlement);
- `7ea8cd4` recoverable 30-day stored-file trash (API views, transitions, expiry sweep, library controls);
- `50adaf1` render interruption recovery (retry supersession + stale-render sweep with DAG propagation);
- `1727341` persisted/recoverable Shorts runs (read-back endpoint, duplicate submission refusal, form recovery);
- `a24ca6f` owner decision sheet, PC launcher full backend inventory, gated trash browser journey.

### Executed verification (VPS only)

- Backend unit cohort: **711 passed, 0 skipped, exit 0** with bundled FFmpeg on `PATH`; 705 passed / 6 skipped without it.
- Real-media cohort: **12 passed** with FFmpeg available.
- Frontend: `test:unit` **108 passed**, `test:email` **24 passed**, `typecheck` exit 0, changed-file ESLint clean.
- `git diff --check`, `compileall`, Ruff differential: clean (no introduced diagnostics).
- Raw logs: `/tmp/vg-evidence/backend-unit-2026-12-20.{log,xml}`, `/tmp/vg-evidence/backend-unit-ffmpeg-2026-12-20.{log,xml}` (ephemeral, summarised in the register).

### Still not executed (unchanged gates)

Docker/Compose builds, registered worker + Redis interruption runs, `tests/integration` and `tests/integration_recovered` against a live isolated PostgreSQL/Redis, Playwright browser journeys, production Next.js build (forbidden on this VPS), and every live provider/payment/email/S3 effect.

### Exact next actions

1. Push this checkpoint; verify the remote SHA equals the local tip.
2. Kevin: independent review of the launcher, then of the new adoption/trash/render/Shorts slices.
3. PC: run `backend/scripts/run_pc_acceptance.ps1` from the clean published tip (commands in `docs/audits/PC_ACCEPTANCE_RUNBOOK.md`).
4. Owner: answer `OWNER_DECISION_SHEET.md` items 1–6 for the complete approved product, 7–9 for production deployment.
5. After the composed run, send Kevin the candidate-bound evidence; do not merge to `main` or deploy without Product Owner authorisation.

## OpenCode closure checkpoint — 2026-12-20

Current engineer: OpenCode (sole engineer; no subagents). Branch: `codex/performance-integration-clean`, source base `b7c71f344822e364d674a6affc04775e07cd4abe` (remote SHA previously verified). All dirty work was preserved; nothing was stashed, reset, cleaned or discarded. This is producer implementation and bounded verification only, not independent acceptance or production readiness.

Published implementation successor: `2528b82ab781b450b05ffa604e7b0abbc75eeb40` on `origin/codex/performance-integration-clean`; exact remote SHA verified with `git ls-remote`. This immediately following documentation-only checkpoint records the evidence; the launcher requires a clean worktree whose HEAD equals the published branch tip and will record the exact tip SHA when run on the PC.

### Implemented corrections

- **VG-OPS-002:** `backend/app/scheduler/tasks.py` now settles each stuck generation in its own `system_session` transaction through `_settle_stuck_generation`. A refused settlement rolls back only that record and is followed by `_queue_financial_settlement_review` in a second isolated transaction that durably writes `reconciliation.status = required` / `reason = financial_settlement_refused` and opens or reopens the existing review case with sanitized `error_type` evidence. If review persistence fails, that transaction also rolls back, a sanitized `reconciliation_financial_refusal_review_failed` warning is emitted, the page still commits, and the saved cursor is held before the unresolved record (`stuck[blocker - 1]`, or no cursor advance when blocker index is 0) so it remains eligible. A refused record is never marked settled. Composed PostgreSQL coverage is authored in `backend/tests/integration_recovered/test_credit_refund_idempotency_recovered.py` and passed as a unit/contract regression only where mocked; real Docker execution remains pending.
- **VG-ADM-006:** Kept the accepted correction: persisted `requesting`/`unknown` remote cancellation outcomes are never blindly re-dispatched by scheduler or worker; they are forced into existing observation/review (including reopening a resolved case), credits remain held, and post-I/O outcome recording re-enters a fresh system-role transaction and compares provider request and model identity. Focused unit coverage only in this checkpoint.
- **VG-FIN-007:** `frontend/src/lib/dubbing-submission.ts` persists `dispatched` with the validated request/key, conservatively treats missing/legacy markers as possibly dispatched, and writes `dispatched: true` before `create()`. Only a key-matched, structurally authoritative pre-admission refusal (`admission: refused`, `generationCreated: false`, `reservationCreated: false`) releases the pending identity, and only when no earlier attempt may have been dispatched; otherwise the original request/key/pending record is retained and the refusal becomes an error requiring recovery. Server authority remains narrowly FastAPI framework request validation (HTTP 422 with a detail list) mapped in `frontend/src/lib/backend.ts` and `frontend/src/actions/workflows.ts` to `REQUEST_VALIDATION_ERROR`; generic 400/409/500 and transport failures do not authorize clearing identity. The form restores the selected file and clears pending on the first definitive refusal. Dubbing unit regressions: 9 passed.
- **PC acceptance runtime (still awaiting independent runner review and actual PC execution):**
  - `backend/scripts/initialize_test_app_role.sh` deterministically creates/resets distinct non-superuser `vividgen_migrate` and `vividgen_app` roles, makes migrate own the database/core/auth schemas, prevents app DDL, and grants scoped DML/schema usage.
  - `backend/docker-compose.test.yml` defines dedicated PostgreSQL/Redis volumes and internal network, host loopback-only bindings (`127.0.0.1:55432/56479/58001/13001`), non-admin migration authorities, isolated API/worker/runner, and production-mode frontend (`next start`) with captured email.
  - `backend/Dockerfile.test` is the standalone pinned Python 3.12 test/API/worker/migration image (old overlay `backend/Dockerfile.test-api` deleted). `frontend/Dockerfile.test` builds Prisma migrate and production Next.js builder/runner stages on an OpenSSL/ca-certificates base; build-time email guard uses a fixed synthetic test identity while Compose runtime identity must match the launcher-generated UUID.
  - `frontend/src/lib/email/transport.ts` allows production `capture` only with `APP_ENV=test`, `VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED=true`, and matching canonical UUID identities; `frontend/src/lib/auth.ts` supplies those runtime values. Default production capture without full evidence still refuses.
  - `frontend/e2e/test-database.ts` replaces unsafe legacy SQL: values are psql `-v` variables, psql meta-commands/variable names are rejected, device/database/role/cluster/non-superuser identity is verified inside the session via `\gset`/`\if` before fixture SQL, and only then is `app.is_system_context` set session-scoped without emitting a rows-poisoning result. `seed-editor.mjs`, `editor.spec.ts`, `library.spec.ts`, `global-setup.ts`, and `test-db-container.ts` use this helper and verify host topology/identity. Seed fixture SQL and cleanup are namespaced.
  - `backend/app/testing/isolation.py` and `backend/scripts/verify_isolated_test_runtime.py` validate live PostgreSQL/Redis identity, Compose labels, dedicated volumes, internal-only network, all bound ports loopback-only, production frontend command, worker command, and contained provider/email/payment configuration.
  - `backend/scripts/run_pc_acceptance.ps1` is the fail-closed Windows PC launcher: clean published tip preflight (local HEAD equals `origin` branch tip), tool versions, refusal of pre-existing project containers/volumes/network and reserved ports, generated ignored `backend/.env.pc-test` with distinct random secrets and UUID, Compose config validation, image builds, PostgreSQL/Redis start and infrastructure identity verification, Alembic and Prisma migrations plus role/owner/privilege/head/`auth._prisma_migrations` readbacks, production API/worker/frontend startup and live isolation endpoint verification, recovered/focused backend tests, seed plus host Playwright, sanitized log/summary evidence, and own-resource cleanup unless `-KeepRuntime`. The launcher overrides stale host `VIVIDGEN_TEST_*` credentials in-process and restores host env afterward. No PowerShell exists on this VPS, so the launcher was reviewed statically only.

### Bounded verification executed

Environment: VPS with no Docker/Redis and no PowerShell; Python venv `/home/developer/.hermes/cache/scratch/vivid-closure-venv` (Python 3.12), Node 22.23.5, local PostgreSQL 16.16 binaries used only in a temporary loopback test cluster under `/tmp/opencode` (stopped and removed afterward). No production build was attempted on this VPS, and no live provider, payment, email, storage, or production service was touched.

- Backend focused pytest: `/home/developer/.hermes/cache/scratch/vivid-closure-venv/bin/python -m pytest -q tests/test_isolated_test_environment.py tests/test_scheduler_refund_fairness.py tests/test_scheduler_sweep.py tests/test_provider_cancellation_job.py tests/test_dubbing_admission_refusal.py` — **98 passed**, exit 0. Changed backend modules passed `compileall`.
- Frontend: `npm run test:unit` — **103 passed**, exit 0; `npm run test:email` — **24 passed**, exit 0; `npm run typecheck` — exit 0; changed-file ESLint — exit 0; Dubbing unit file — **9 passed**, exit 0.
- Shell/syntax: `sh -n backend/scripts/initialize_test_app_role.sh backend/scripts/start_isolated_test_redis.sh`, `git diff --check`, Compose YAML parse — passed.
- Temporary local PostgreSQL runtime evidence (not Docker acceptance): ran `initialize_test_app_role.sh`; verified both roles are non-superuser LOGIN with expected attributes and migrate owns database/core/auth; Prisma 6.19.1 `migrate deploy` and `migrate status` as `vividgen_migrate` succeeded and stored `_prisma_migrations` in the `auth` schema (`auth._prisma_migrations`, owner `vividgen_migrate`); Alembic `upgrade head` as `vividgen_migrate` succeeded through `0027_scheduler_recovery_checkpoint` (36 core tables); all launcher readback queries returned the expected owner/privilege/head/migration results; psql rendered the `to_regclass(...) IS NOT NULL` row as `t`/`f`, so the launcher expectation was corrected to cast that boolean to text (`true`/`false`); fixture plan SQL ran as `vividgen_app` with system context and returned exactly one data row, while a mismatched cluster identity exited 3 with the refusal error; extracted seed and cleanup SQL both succeeded as `vividgen_app` on the migrated schema and were then removed. The temporary cluster and files were stopped/removed.

### Remaining gates / external inputs

- Actual Windows PC execution of `backend/scripts/run_pc_acceptance.ps1` against a clean pushed candidate SHA: Docker image builds, Compose topology/health, Redis/worker/ARQ recovery, recovered integration tests, host seed/Playwright browser journey, and launcher evidence capture/cleanup. Do not authorize database-writing PC execution before Kevin's independent review of the runner.
- Independent review/acceptance of VG-OPS-002, VG-ADM-006, VG-FIN-007, and the runner remains open; production readiness is not claimed.
- Owner inputs for numeric/business/payment/Polar/quota/ops policies remain external blockers as recorded in the closure register.

## Latest steering — hybrid acceptance / Kevin review of 75bb084

- Published acquisition correction: `b7c71f344822e364d674a6affc04775e07cd4abe`; exact remote SHA verified. Its 17-case acquisition/validation cohort passed; no paid or live media effects.
- Kevin residual successor now implemented locally: VG-OPS-002 uses a separate settlement session per record; refusal explicitly rolls back, durably marks reconciliation and opens/reopens the existing review case, then continues the page without expiring its ORM rows. The invalid-then-valid composed PostgreSQL test now checks both ledgers and replay instead of expecting the whole sweep to raise (compiled, PC execution pending).
- VG-ADM-006: `requesting`/`unknown` remote cancellation is not re-sent by scheduler or worker. It is forced into existing observation/review (including reopening a previously resolved case); credits remain held. Post-I/O outcome recording re-enters a fresh system-role transaction and compares provider request/model identity. Registered-worker restart/uncertainty regression extended with contained Fal and owned Redis result-loss injection; compiled, not executed.
- VG-FIN-007: serializable, key-matched no-admission refusal unlocks the form and permits corrected intent. The actual server-action authority is narrowly FastAPI structural request validation (422 detail-list), which executes before generation admission; a real ASGI regression proves admission is not called. Generic 400/409/500, transport failure and mismatched refusal retain the original identity. Broader business refusals without an explicit authoritative contract remain fail-closed; do not infer no reservation from HTTP status alone.
- RED evidence: refund page aborted on missing budget; unknown/requesting cancellation invoked the provider again; Dubbing refusal was treated as successful generation; mixed loopback/public listener passed preflight. Corrections pass the focused backend cohort: 83 passed, exit 0 (`vivid-kevin-residuals-verified.log` in scratch); Dubbing helper: 6 passed; frontend typecheck exit 0. Changed frontend lint had one unnecessary assertion, corrected; rerun remains due.
- Docker-specific port verification now requires ALL configured and active publications to be approved loopback bindings, not merely one good entry. Internal PC browser runner, safe SQL fixtures, reproducible production build/image path and Windows launcher are still implementation work, not an external-only blocker. Do not execute legacy fixtures or authorize PC database writes before independent runner review.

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
