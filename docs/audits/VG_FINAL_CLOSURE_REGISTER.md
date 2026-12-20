# Vivid Gen V2 — Final Closure Register

Baseline checked: `codex/performance-integration-clean` at `831f924711cd371994fa50c922365f7cdfea457f` (2026-12-16). VG-OPS-001 correction committed as `a8a05cd`. The integration branch matched `origin` at inspection. This register consolidates the Campaign III work; it does not claim completion or Kevin acceptance.

## Six release groups

| Group | Original IDs / scope | Current disposition | Remaining work and minimum evidence |
|---|---|---|---|
| VG-CLOSE-01 — Safe runtime and browser | VG-TST-001, VG-TST-002 | **BLOCKED — INFRASTRUCTURE** for browser execution; host isolation guard correction is reported. The approved Compose project, dedicated volumes and internal app identity were observed, but the configured host mappings are not active. | Adapt the Echo in-network runner proposal to verify the actual internal topology and service identities without relying on host ports or Docker socket access. Run one authenticated browser action and read its persisted result back. Preserve the host-mode live-port guard. |
| VG-CLOSE-02 — Generation and financial integrity | VG-FIN-001/002/003/005/006/007; VG-GEN-001/002/003; VG-OPS-001/002; VG-ADM-001–006 | **CORRECTION REPORTED** for VG-OPS-001, VG-FIN-006, and VG-ADM-005/006. Remaining open defects include Dubbing replay and terminal-result recovery. | Prove contained Dubbing replay and provider-result adoption with persisted readback. Use existing database/Redis/workers and focused failure injection. |
| VG-CLOSE-03 — Media, editor and rendering | VG-EDT-001; VG-MED-001–004 | Prior source corrections are recorded for upload identity, storage retry fairness and preview freshness. **OPEN — PRODUCT DEFECT / VERIFICATION** remains for bounded acquisition, recoverable publication, Shorts output recovery and actual media/render evidence. | Use contained storage and small synthetic media to prove size bounds, identity pinning, publication recovery, referenced-object preservation, cleanup idempotency, current preview freshness and playback/download bytes. No live S3. |
| VG-CLOSE-04 — Frontend and customer workflows | VG-UI-001–007; VG-SEC-001; launch-scope Stitch artifacts listed in the mapping | Several UI corrections are reported; the historical checklist still records 27 in progress. Browser acceptance is unverified. Existing creation workflows require route-by-route interaction evidence; no new tools are authorized. | Reconcile each of the 58 existing checklist rows without changing inventory. Complete dependency-ready screen-family controls and states; correct project paging, dashboard metric semantics, article/source consistency and supported upload progress. Verify supported journeys in the isolated browser runtime. |
| VG-CLOSE-05 — Commercial contracts and owner decisions | VG-FIN-004 plus `credit_packs_invoicing`, `credits_billing_minimalist`, `mobile_account_credits_top_up`, `mobile_asset_vault`, `project_storyboard_master_cut_export_modal_state`, `studio_settings_transfer_ownership_archive_modal`, `studio_settings_workspace_defaults` | Paid production/export is **safely gated**; seven artifacts remain **BLOCKED — OWNER DECISION** or backend contract. No prices, invoice contract, archive/team capability, or quota were invented. | Prepare one concise decision sheet covering quote/approval/budget binding, packs/currency/payment products/invoices, storage lifecycle, archive and workspace defaults. Continue independent work while decisions remain open. |
| VG-CLOSE-06 — Frozen candidate and acceptance | Cross-cutting; all 33 finding IDs and all 58 Stitch artifacts | **OPEN — VERIFICATION**. No complete candidate-bound browser/runtime acceptance or Kevin approval is recorded. | After implementation, freeze one SHA; verify exact service/image/lockfile identity; run the mandatory backend, frontend, browser, worker/Redis, media/render, financial and admin journeys against that candidate; hand the evidence to Kevin. Do not merge to main or deploy. |

## Finding-to-group map

| Group | IDs |
|---|---|
| VG-CLOSE-01 | VG-TST-001, VG-TST-002 |
| VG-CLOSE-02 | VG-FIN-001, VG-FIN-002, VG-FIN-003, VG-FIN-005, VG-FIN-006, VG-FIN-007; VG-GEN-001, VG-GEN-002, VG-GEN-003; VG-OPS-001, VG-OPS-002; VG-ADM-001, VG-ADM-002, VG-ADM-003, VG-ADM-004, VG-ADM-005, VG-ADM-006 |
| VG-CLOSE-03 | VG-EDT-001; VG-MED-001, VG-MED-002, VG-MED-003, VG-MED-004 |
| VG-CLOSE-04 | VG-UI-001, VG-UI-002, VG-UI-003, VG-UI-004, VG-UI-005, VG-UI-006, VG-UI-007; VG-SEC-001 |
| VG-CLOSE-05 | VG-FIN-004 |
| VG-CLOSE-06 | Cross-cutting acceptance of all 33 IDs; not a duplicate defect owner |

## Current execution checkpoint

- The saved Stitch mapping reports 58 artifacts: 35 launch scope, 23 approved out of scope; its last recorded launch statuses are 1 complete, 27 in progress, 4 backend blocked and 3 product-decision blocked. These are carried as the prior checklist state, not a fresh browser acceptance count.
- Current implementation commit: `e84f0009a56d323c251d2f83e931ce839841836a`; the prior candidate baseline was `831f924711cd371994fa50c922365f7cdfea457f`.
- Host browser verification is rejected by the upgraded preflight because active Docker host-port mappings are absent. Existing Echo commit `e809eab` is a design reference only; its launcher still requires host-port reachability and its browser build still invokes Prisma install scripts.
- VG-OPS-001 has a contained PostgreSQL/Redis/registered-worker regression covering queue acceptance with a lost acknowledgement, the real stale-dispatch recovery sweep, stable ARQ job identity, one persisted voice result, and downstream render admission. The API and worker were inert: voiceover was disabled, with no provider or storage call.
- VG-FIN-006 and VG-ADM-005/006 have correction evidence from the isolated PostgreSQL stack and focused tests. Next: continue the remaining generation lifecycle findings, beginning with durable Dubbing replay (VG-FIN-007) and terminal-result recovery (VG-GEN-002). No new container/image or migration operation was needed for these slices.

## VG-OPS-001 — Durable production task queue admission

**Status:** CORRECTION REPORTED — not independently verified.

**Root cause:** The scheduler committed a task as `RUNNING` before ARQ admitted it. A Redis acknowledgement loss could therefore leave a task appearing to execute even when the queue had not accepted it. The queue helper also lacked a persisted stable job identity, so a retry could submit the same logical work twice.

**Correction:** Persist the dispatch UUID and `DISPATCHING` state before queue publication; pass that UUID as the ARQ `_job_id`; mark `QUEUED` only after admission returns; let the registered worker take a row lock and transition to `RUNNING`. A bounded five-minute recovery sweep replays ready or stale dispatch intents with the original identity. Dispatch metadata is stripped when the worker claims the task and excluded from customer-facing production responses.

**Changed files:** `backend/app/core/constants.py`, `backend/app/jobs/production.py`, `backend/app/jobs/queue.py`, `backend/app/models/production_task.py`, `backend/app/orchestration/scheduler.py`, `backend/app/routers/productions.py`, `backend/app/scheduler/scheduler.py`, `frontend/src/components/projects/production-dag-panel.tsx`, and the focused backend unit/integration tests.

**State and transaction trace:**

1. PostgreSQL row lock verifies the task is still READY or has an existing resumable dispatch identity.
2. One commit stores `DISPATCHING` plus the stable UUID before Redis is called.
3. ARQ receives a deterministic ID, `production-task:{task_id}:{dispatch_id}`.
4. Successful queue admission is followed by a locked refresh and a commit to `QUEUED`; if the worker already claimed it, the scheduler preserves `RUNNING`.
5. Recovery reuses the stored ID. Worker execution claims the row under lock, transitions it to `RUNNING`, and removes the private dispatch metadata before work starts.

**Verification:** Local unit command `./.venv/Scripts/python.exe -m pytest backend/tests/test_production_task_dispatch.py backend/tests/test_worker_claims.py backend/tests/test_scheduler_enqueue_volume.py backend/tests/test_scheduler_sweep.py -q --tb=short` — 67 passed. Isolated-container command executed from `/tmp/vg-c3`: `PYTHONPATH=/tmp/vg-c3:/app pytest tests/integration/test_scheduler_query_counts.py tests/integration_recovered/test_generation_completion_handoff_recovered.py tests/integration_recovered/test_production_task_dispatch_e2e_recovered.py -q --tb=short` — 11 passed. The e2e test used the isolated PostgreSQL role/database and Redis database 15, and the real `WorkerSettings.functions` registration with the actual `run_voice_task` handler. Unit tests add coverage for worker claiming, scheduler-loop error isolation, and private-metadata redaction. No live provider, S3, payment, or database migration was used.

**Limits:** This establishes one contained voice-task handoff and one downstream admission; it does not prove provider generation, paid settlement, render execution, worker crash after transition to RUNNING, or browser access. The host Docker-port guard remains fail-closed. Full queue/browser candidate verification remains open. Implementation commit: `a8a05cd3d87d468acf15848296b16e28f48d1f5b` (CORRECTION REPORTED; Kevin acceptance remains open).

## VG-FIN-006 — Authoritative generation refund recovery

**Status:** CORRECTION REPORTED — not independently verified.

**Root cause:** The stuck-generation scheduler previously used values observed before provider I/O to decide and calculate refunds. It did not reliably validate the latest provider attempt and did not atomically mirror the credit refund into the linked production budget. A cancellation or other terminal transition could make that observation stale.

**Correction:** The scheduler now delegates refund authority to `GenerationService.settle_reconciliation_failure`. That method reloads and locks the generation, rechecks its expected status and provider request identity, validates the latest persisted attempt and its request ID, confirms provider/model binding for provider-terminal failures, locks and validates the original reservation, rejects existing refunds and unresolved reconciliation states, and applies the credit refund, production-budget refund, and generation transition in the caller's transaction. Unsupported, ambiguous, cancelled, changed, or stale states return without financial effects. Submission attempts retain their provider request identity in `response_metadata` for this correlation.

**Changed files:** `backend/app/services/generation/service.py`, `backend/app/scheduler/tasks.py`, `backend/tests/test_scheduler_sweep.py`, `backend/tests/integration_recovered/test_credit_refund_idempotency_recovered.py`, and this register.

**Verification:**

- Local command `.venv\Scripts\python.exe -m pytest backend/tests/test_scheduler_sweep.py backend/tests/test_credit_refund_idempotency.py -q --tb=short` — **47 passed**.
- Isolated PostgreSQL command, in the dedicated API container: `PYTHONPATH=/tmp/vg-c3:/app pytest -o asyncio_mode=auto -o markers=integration tests/integration_recovered/test_credit_refund_idempotency_recovered.py -q --tb=short` — **11 passed**. The cases include persisted balance and credit-ledger checks, production-budget counter and ledger checks, duplicate settlement replay, stale provider observation rejection, and existing refund idempotency/concurrency scenarios.
- The accepted stack was `vividgen-p0-test` (dedicated PostgreSQL and Redis services/volumes, isolated API runtime); no development database, live provider, payment, external storage, migration, or production service was used.
- `git diff --check` passed before this report update.

**Transaction and state trace:** scheduler provider polling occurs outside the settlement transaction. On a terminal failure, the scheduler supplies the observed status and provider request ID only as compare conditions. The service locks and reloads the generation, validates the latest attempt and original reservation, then writes the idempotent credit refund, matching production-budget ledger/counter movement, and `REFUNDED` generation state. The scheduler commits once after the service reports a valid transition. A repeated or stale observation produces no second ledger movement.

**Limits:** Unit tests exercise the scheduler recovery branches, while PostgreSQL integration tests exercise the settlement service and persisted financial state. No live provider call or full authenticated browser scenario was run. The provider status result is synthetic; this evidence does not establish real Fal behavior or independent acceptance. Legacy attempts without the newly retained provider-request identity deliberately fail closed and need an operator recovery path rather than automatic refund. Kevin's independent review remains required.

## VG-ADM-005/006 — Current-attempt provider evidence and cancellation-safe acceptance

**Status:** CORRECTION REPORTED — not independently verified.

**Root cause:** Provider observations were bound to request and model IDs, but not to the specific current `GenerationAttempt`. An older observation could therefore be reused after a newer attempt was recorded. The accepted-provider decision also changed every eligible generation to `PROCESSING`, which erased a committed `CANCELLATION_REQUESTED` state and did not dispatch a provider cancellation after recovering its request ID.

**Correction:** Provider observation now snapshots the current successful Fal attempt's ID, attempt number, model, and request ID before the network lookup. It holds no database lock during that lookup. It then reacquires locks in generation-before-review-case order and revalidates the reconciliation state, generation state, model, request identity, and exact current attempt before recording evidence. Resolution requires the evidence attempt identity to match the latest persisted attempt. Observations and resolutions are limited to `PROCESSING` or `CANCELLATION_REQUESTED`, so an adopted `POSTPROCESSING` result cannot be overwritten. On accepted provider outcome after a committed cancellation, the generation remains `CANCELLATION_REQUESTED`, the request ID/contact state is recorded, and the existing cancellation queue entry point is invoked after commit.

**Changed files:** `backend/app/routers/admin.py`, `backend/app/services/admin/provider_outcome_evidence.py`, `backend/tests/test_admin_provider_outcome_evidence.py`, `backend/tests/integration_recovered/test_admin_provider_observation_recovered.py`, `backend/tests/integration_recovered/test_admin_review_lock_order_recovered.py`, and this register.

**Transaction and state trace:** Provider I/O runs without row locks. The observation route re-locks generation then case, refreshes the current attempt, and commits only if all identifiers still match. The resolution route uses the same lock order and refuses stale attempt evidence. For accepted work, it commits the recovered provider ID and preserved cancellation state before submitting the stable cancellation job; it never changes a cancelled request back to ordinary processing. Refund/charge decisions remain in the existing audited admin branches.

**Verification:**

- Isolated-container command using the dedicated PostgreSQL test database: `PYTHONPATH=/tmp/vg-c3:/app pytest -o asyncio_mode=auto -o markers=integration tests/test_admin_provider_outcome_evidence.py tests/integration_recovered/test_admin_provider_observation_recovered.py tests/integration_recovered/test_admin_review_lock_order_recovered.py -q --tb=short` — **32 passed**. Coverage includes stale evidence before resolution, a newer attempt during provider polling, a generation advancing to `POSTPROCESSING` during polling, cancellation-preserving acceptance and cancellation dispatch, production-linked admin resolution, both lock arrival orders, and the restored-old-lock-order mutation sensitivity check. The tests in this command did not access Redis.
- Local command `.venv\Scripts\python.exe -m pytest backend/tests/test_admin_provider_outcome_evidence.py -q --tb=short` — **8 passed**.
- `.venv\Scripts\python.exe -m compileall -q backend/app/routers/admin.py backend/app/services/admin/provider_outcome_evidence.py` — **passed**.
- No real Fal call, payment, storage mutation, migration, or production service was used. The provider and cancellation enqueue calls in the new route tests are inert fakes; existing PostgreSQL lock-order tests use the isolated database.

**Limits:** The contained evidence verifies the admin decision and cancellation enqueue request, not execution of the cancellation worker against a provider. Browser verification and independent Kevin acceptance remain open. An enqueue failure occurs after the admin decision commits; the API returns a safe retry instruction, and the existing generation cancellation endpoint can re-enqueue the stable job.

## Acceptance rule

“Correction reported” means implementation and producer evidence only. Every finding and screen remains unaccepted until the independent reviewer evaluates the candidate-bound evidence. Safe limited-functionality, complete approved product, and deployment-ready status must be reported separately.

## Latest owner/independent steering — hybrid lane

Kevin's supplied review of `75bb084` accepts the bounded VG-UI-006 correction; VG-FIN-003 and VG-SEC-001 remain independently closed for their existing bounded requirements. New mandatory residual VG-OPS-002 concerns refund-page fairness after a refused production mirror. VG-ADM-006 additionally requires no blind replay of uncertain remote cancellation; VG-FIN-007 additionally requires release of definitively refused, never-admitted Dubbing intent. These residuals are OPEN, not covered by the previous 636/95 subset counts.

Owner selected Windows-PC Docker acceptance and lightweight VPS implementation/testing. No Docker/Podman installation or production-build retry on the shared VPS. Native inspection found usable PostgreSQL 16 binaries, cached Chromium and bundled media tools, but Redis is absent from inspected locations and unprivileged namespace probes failed. No native service or database was provisioned. Available RAM varied around 2.2–2.5 GiB, swap is full, disk has 12 GiB free. Cache/workspace size observations and non-destructive recovery opportunities are in `HERMES_CONTINUATION.md`; no files, processes, worktrees, services or swap were changed to reclaim resources.

VG-MED-001 / VG-GEN-002 acquisition sub-boundary is corrected: the existing generation download now has a streaming byte cap and declared-size consistency check, safe partial-file cleanup, HTTPS-only remote acquisition, test/development-only packaged local fixtures, and sanitized HTTP failures. Producer focused verification: 17 passed, exit 0 (`tests/test_generation_acquisition.py tests/test_generation_output_validation.py`). This is not closure of validated-object identity, recoverable publication, actual scheduler/worker adoption or financial acceptance. Those remain mandatory.

## Linux closure campaign — December 20, 2026

The starting source was verified clean at `442dc82efceaefc5c4aaa266d268751d2b742221`, matching fetched origin. The latest owner-supplied Kevin review (December 19, 19:00 Africa/Lagos) supersedes historical blanket statements above: bounded VG-FIN-003 and VG-SEC-001 requirements are independently closed; VG-ADM-005 current-attempt binding is source-verified. No other independent closure is claimed.

### Immediate residual corrections

| Finding | Current correction | Actual evidence / remaining gate |
|---|---|---|
| VG-OPS-001 | Maintained dispatch recovery also discovers committed terminal task outcomes whose dependency propagation has not completed. It replays DAG propagation, not provider work. Completion metadata is recorded only after handoff and hidden from customer responses. Recovery exception logging uses scalar `task_id` after rollback. | New unit regressions first failed for the missing terminal selection and rollback-expired ORM access. Focused combined residual suite: 111 passed, exit 0. Existing real PostgreSQL/Redis/registered-worker test extended for interruption after voice terminal commit and progression of a captions child; execution remains infrastructure-blocked. |
| VG-FIN-006 | Required production refund budget now raises when missing; an existing generation refund mirror must match amount, budget and owner. Standalone generation remains exempt. Contradictions cannot silently authorize a successful refund transaction. | Missing-budget and lower/higher-amount tests first failed, then passed. Unit-only evidence; composed scheduler-to-ledger PostgreSQL acceptance remains open. |
| VG-ADM-006 | Stuck-generation sweep re-admits persisted cancellations with a known provider request and unresolved dispatch outcome, using the existing stable cancellation job ID. Required provider reconciliation and confirmed accepted/rejected/unsupported cancellation outcomes are not re-admitted. | Three recovery regressions first failed with no dispatch, then passed. Focused worker/settlement/current-attempt tests included in the 111-pass batch. Actual admin-commit → Redis/registered-worker restart journey remains open. |
| VG-FIN-007 | Dubbing stores the validated upload, immutable action request and idempotency key before network submission, scoped to the authenticated account. Reload restores settings; unresolved intent cannot be replaced silently. | Four producer unit regressions passed after failing first. Existing backend replay lookup precedes upload validation. Authenticated lost-response/reload with one real reservation remains unverified. |
| VG-UI-007 | Article responses and submissions bind to the requested URL plus revision. URL changes clear prior text/review; stale responses, errors and completion callbacks cannot attach to a newer URL. | Three source-identity/deferred-response unit regressions passed after failing first. Actual authenticated browser journey remains open. |
| VG-UI-005 | Project API now orders by `(created_at DESC, id DESC)`, returns owner/filter-bound continuation and rejects cursor/offset mixing. Frontend follows returned cursors and serializes page/search requests, preserving legacy offset clients. | Focused API/repository suite: 17 passed. Client cursor regression first failed with a missing cursor. Added real two-session insert/delete/timestamp-tie regression under the strict recovered fixture; not executed because runtime is unavailable. |
| VG-UI-006 | Processing metric is explicitly labeled `Processing (recent)` when the generation response has older pages; generation lower-bound labels use actual `has_more`, not an assumed 50-row threshold. | Label regression first failed, then corrected. This is scoped-data semantics, NOT an account-wide processing aggregate or completed T06 acceptance. |

Commands/logs and exact continuation are in `HERMES_CONTINUATION.md`. This is implementation progress, not completed product scope, complete regression, or release acceptance. No database or infrastructure was provisioned.

### Consolidated owner input sheet (existing policies are not reopened)

| Existing rule | Missing input / recommendation | Owner authority and blocked work | Independent work |
|---|---|---|---|
| Dedicated synthetic Vivid runtime; no shared/production data | Authorize owner-operated container-engine installation plus a fresh dedicated Compose project and synthetic Alembic/Prisma migrations. Prefer existing VPS, no added paid infrastructure. No Docker/Podman or sudo access currently exists for this engineer. | Shared-host network/disk/RAM impact requires operator approval. Real worker, PostgreSQL, Redis and authenticated browser acceptance blocked. | Unit regressions, recovery corrections, safe runner implementation and frontend contracts. |
| PD-62–66/88: one verified, abuse-controlled starter grant and eligible free video | Measured starter credit amount, free allowlist/settings and actual provider grant evidence. Recommend retaining disabled production admission until measured and verified. | Owner controls economics/provider accounts; real free grants remain gated. | Configurable grants/limits with synthetic fixtures. |
| PD-65–68/86–87: one saved free Director plan, paid reruns approved | Director model/provider, bounded token costs and paid-plan price. Recommend one explicitly configured supported model with a bounded token budget. | Commercial/model authority; paid Director remains gated. | Saved-plan entitlement/replay and editing behavior. |
| PD-67–70/89–93: capped quotes and atomic exposure limits | Production quote values/catalog, margin approval, per-action/daily bounds and operations timezone. Recommend UTC as one explicit reset timezone, subject to owner approval; no numeric values inferred. | Owner controls financial exposure and business calendar. Paid generation/export blocked where configuration absent. | Quote binding, atomic reservations and synthetic exposure tests. |
| Exactly three one-time credit packs, Polar retained | Quantities/prices, currency/tax, Polar product IDs and refund mapping. Recommend three versioned one-time mappings, no subscriptions. | Owner/payment/legal configuration; live checkout and invoicing not operational evidence. | Contained signed-event reconciliation and replay prevention. |
| PD-71/74–76/94–106: one account storage quota, 30-day trash, durable threshold warnings | Numeric quota and measured storage/egress costs. Recommend one configurable account-wide byte limit; 30-day trash and 80/95/100 thresholds are already settled. | Owner controls costs; no production quota value invented. | Reservation, actual-size reconciliation, trash and contained storage tests. |
| PD-72/73/82: retained exports, quoted premium assets/extra kits | Measured export price, kit/template prices, verified asset licenses. Recommend fail-closed paid actions until explicit catalog entries exist. | Commercial and licensing authority. | Synthetic FFmpeg, preview entitlement, export identity and basic kit operations. |
| PD-56/97/107–108: operational deadlines, durable notifications, verified account cleanup | Operations timezone/holiday calendar, alert recipients/channels, delivery configuration and legal minimum-retention rules. Recommend capture-only delivery for acceptance; UTC only if approved. | Owner/operator/legal authority; production alerts/email/legal deletion completion blocked. | Durable in-app state, bounded capture-delivery retries and pending cleanup UI. |

Infrastructure proposal boundaries: observed 4 CPUs, 7.8 GiB RAM (2.9 GiB available), swap effectively full, 14 GiB disk available. Do not start a build/runtime concurrently with other memory-heavy work. Ubuntu package candidates observed: `docker.io=29.1.3-0ubuntu3~24.04.2`, `docker-compose-v2=2.40.3+ds1-0ubuntu1~24.04.1`. Proposed operator prerequisite command is `sudo apt-get --simulate install docker.io=29.1.3-0ubuntu3~24.04.2 docker-compose-v2=2.40.3+ds1-0ubuntu1~24.04.1`; actual install/daemon startup needs explicit approval and an InvoiAI networking impact check. Do not grant the agent Docker-group or unrestricted root/MCP access as a shortcut. Subsequent Compose commands must use only `-p vividgen-p0-test -f backend/docker-compose.test.yml`, a dedicated ignored synthetic env file, resource caps and verified fresh volumes; no migrations before endpoint/role/topology proof. The internal browser mode is not yet accepted, so this is not an executable browser-run claim. Rollback: stop/remove only campaign-created test containers/network, preserve named test volumes and evidence; operator may stop the newly installed daemon only if no other workload has adopted it. No broad prune, volume deletion, service interruption, or database reset.

### Existing ticket reconciliation (primary owner; no invented identifiers)

These are launch requirements, not additional tickets on top of Kevin findings or Stitch artifacts. Each remains open for its stated evidence gate; historical source corrections are preserved, not reimplemented. This is a scope/disposition map, not a claim that every required workflow has been completed.

| Closure group | Existing product IDs | Current disposition / next executable work |
|---|---|---|
| VG-CLOSE-01 | V2-024 | Infrastructure blocker. Operator approval/access and verified isolated topology must precede provisioning/migrations and real browser/worker execution. |
| VG-CLOSE-02 | V2-003–007, V2-016, V2-019–021, V2-028–029, V2-032–034, V2-037 | Corrections reported / missing verification, with genuine remaining implementation. Preserve locking, accepted-attempt identity, ambiguity holds, cancellation safety and partial-settlement policies. Execute composed generation/refund/admin/restart paths; finish distinct unsupported admission/settlement contracts without enabling live effects. |
| VG-CLOSE-03 | V2-012–014, V2-031 | Product defects and missing verification. Bounded acquisition, recoverable publication, quota/trash, preview entitlement and export identity/financial contracts still require completion. Numeric production pricing/quota inputs are owner dependencies, not permission to omit synthetic contract implementation. |
| VG-CLOSE-04 | V2-011, V2-017, V2-030, V2-035–036 | Corrections reported / product and browser residuals. Stable project continuation and scoped dashboard counts corrected; archive, remaining create/replay, branding/library controls, credit explanations and responsive browser journeys still need verification/completion. |
| VG-CLOSE-05 | V2-001–002, V2-008–010, V2-015, V2-018 | Approved configurable contract implementation plus owner numeric/provider inputs. Existing paid-production/export fail-closed gates preserved. Implement quote/entitlement/exposure/payment contracts with synthetic values; no production prices inferred. |
| VG-CLOSE-06 | V2-025–027 | Missing verification and operational release gates. Preserve query shape/config/RLS safeguards; verify under actual dedicated application role and exact source candidate. No production readiness claimed. |

GitHub readback on December 20: **23 open, 10 closed**. No issue was closed or reopened by this campaign.

| Existing GitHub inventory | Disposition / next action |
|---|---|
| #1–4 authentication configuration, email, password recovery, sessions | Open: source exists; candidate-bound authenticated/security acceptance and applicable hosted configuration remain unverified. Contain email and preserve Better Auth/Prisma ownership. |
| #5 E2E; #6 staging | Open: infrastructure blocker plus missing authenticated journeys. Current host guard is preserved; internal runner still needs positive topology proof. |
| #7 Fal/Polar launch gates | Open: financial/lifecycle implementation and contained acceptance continue; actual provider/commercial settings remain deployment dependencies. No live paid generation or payment allowed. |
| #8 backups/monitoring/release operations | Open: Vivid-specific backup/restore, alerts/recipients and actual runtime operations remain unverified. Do not use InvoiAI resources as substitute evidence. |
| #9–12 / T01–T04 | Open parent requirements: retain instrumentation/read/DAG improvements; obtain current measured read/query evidence rather than optional rewrites. |
| #13–14 / T05–T06 | Open parent requirements: financial authority first; query/credit/entitlement aggregates and measured polling evidence remain. Scoped dashboard labeling does not close T06. |
| #15–19 / T07–T10B | Open parents: preserve completed child slices; finish media/editor/library workflow and current query-plan/browser evidence only where required. |
| #20–21 / T11A–T11B | Open parents: recovery corrections and unit coverage advanced; real isolated registered-worker/Redis interruption acceptance remains blocked. |
| #22 / T12 | Open: complete candidate-bound mandatory suites and independent acceptance, not overlapping historical pass counts. |
| #23–32 | Closed implementation slices remain closed. No blind replay or aggregate claim that their open parents are complete. |
| #33 approved launch workflows | Open: current implementation campaign; owner policies PD-01–109 are not reopened. |

The four preserved branch tips each still have one patch-unique commit against integration (`git log --cherry-pick --right-only`): `d3ca5b8`, `21fb62c`, `045bd19`, `e3aaf02`. None was blindly merged. Performance-only changes remain deferred until a mandatory measured requirement needs them. Delta's WIP browser test remains unexecuted.

### Verification boundary update

Source corrections are pinned in `cf8e2d352a724cd49c3cb2459eb01d126b1e6b00` (backend residuals) and `7f10af2975d8a20c6ce8e6e1ff934e1645fceef9` (customer replay/paging/metrics plus strict regression lanes). The latter was tested with a clean source tree: **636 backend non-database tests and 95 frontend unit tests passed**, with **typecheck exit 0**. Changed frontend ESLint exits 0 with one inherited image warning. These are successor producer results, not sums of the historical batches below. Exact commands, raw logs, source/dependency hashes and source migration inventory are in `evidence/hermes-2026-12-20/manifest.json`. Database migration state, real worker/browser acceptance, full build and independent acceptance remain open. No product/performance ticket is closed by this report.

- Backend non-database suite passed 629 tests after repairing inherited test-collection/harness defects; both integration trees were excluded. The initial malformed cursor test and stale queue mock were real failures, not skipped acceptance. New project-pagination tests are a subsequent change requiring successor verification.
- Frontend unit suite reached 93 passes before the additional dashboard/project continuation regressions; successor totals must come from the next actual run. Type checking caught the newly required `next_cursor` field in the unverified dashboard fallback; that caller is corrected, not bypassed.
- A production frontend build was actually attempted under a transient user-owned systemd scope capped at 1 GiB memory, zero swap and one CPU, with synthetic disabled endpoints/credentials. It reached `Creating an optimized production build` and exited 143. Scope `run-r87b9ebdf69e5403b8264eb4223e781b8.scope` reports `Result=oom-kill`, `MemoryMax=1073741824`. This is a contained resource failure, NOT a build pass. No other application's process was stopped. More build headroom remains an operator dependency.
- Original Stitch checklist parsed as exactly 58 unique artifact rows: 1 source-level Complete, 27 In progress, 4 Backend blocked, 3 Product decision blocked, 23 approved exclusions. No new browser evidence or independent screen acceptance exists; counts are not promoted.
- Existing browser SQL fixtures also need correction before execution: `frontend/e2e/library.spec.ts` uses hardcoded legacy database/role and interpolated SQL. This was discovered without executing those writes. Keep the fail-closed preflight; do not treat these fixtures as acceptance-ready.
