# Vivid Gen V2 launch ticket backlog

**Status:** Decision-aligned tickets; execution started locally on 2026-12-06.  
**Source of truth for eventual issue state:** GitHub Issues in `danielemmzy/Vivid-Gen-V2` (`docs/agents/issue-tracker.md`).  
**Tracking:** Local status and verification evidence live in the execution log at the end of this file. GitHub issue state is not yet created.

## Epic E0 — Safe quote, generation and credit lifecycle (P0)

### V2-001 — Centralize generation quote snapshots

- **Problem/user impact:** Quotes need to cover chosen model/settings and be the maximum user charge; changing price after confirmation surprises users and can create losses.
- **Evidence/areas:** `backend/app/services/generation/pricing.py`; `backend/app/services/providers/fal/catalog.py`; `backend/app/core/config.py`; generation create routes/actions. Current estimate is catalog/Modal estimate with markups; settlement caps charge at reserved credits.
- **Required change:** Define quote service/contract using versioned request inputs, cost provenance/accuracy, variable cost inputs where measurable, credit rounding, quote expiry/staleness and reason codes for recompute. Keep model prices/configuration centrally versioned in existing architecture.
- **Acceptance:** Same inputs + same rate snapshot yield same quote; response includes model/settings, estimate label, total credits and expiry/version; stale/changed quote is rejected before enqueue; no source/browser cost is trusted.
- **Tests:** Unit boundary/rounding and source tests; API contract, stale quote, modified payload, unknown-price behavior.
- **Dependencies/blockers:** Actual rate source, exact cost fields and risk cap; target margin awaits measured costs. **Priority P0. Backend.**
- **DoD:** contract documented, tests pass in future implementation, no unapproved provider call.

### V2-002 — Add mandatory confirmation flow to paid generation UI

- **Problem:** UI must show clear generation summary and quote and capture explicit confirmation.
- **Areas:** `frontend/src/actions/generation.ts`; create forms; generation response/detail components; proposed quote endpoint if absent.
- **Required:** Summary/quote review with continue, choose another quote, cancel; changed quote reason; preserve user inputs. No hidden model/quality substitution.
- **Acceptance:** No action submits paid work before approval; cheaper options have distinct quote/settings; quote changes require fresh approval; accessible keyboard/dialog flow.
- **Tests:** Component/interaction tests for loading/error/stale quote/reject/confirm; action contract tests.
- **Dependencies:** V2-001 and backend contract. **Priority P0. Frontend.**
- **DoD:** every paid generation entry point uses shared quote/confirmation behavior.

### V2-003 — Wire per-intent idempotency through all generation submissions

- **Problem:** Repeat clicks, retries, tabs or response replay can create extra jobs/reservations.
- **Evidence:** `docs/audits/2026-12-05_V2_REPEAT_SUBMIT_AND_ACTION_TRACE_ADDENDUM.md`; frontend generation actions omit optional header; some manual shot paths have no key/lock.
- **Required:** Stable client key per intentional action, retained for the associated record's lifetime; bind to user/operation and persist a canonical request fingerprint. Server returns same result for same key/fingerprint and conflict for changed payload. Concurrent requests converge to one result. Add protection to dubbing/manual shot, project creation and export flows.
- **Decision extension:** project-create replay returns the same project and planning job; active shot submit/regenerate replay returns the existing job; intentional post-terminal regeneration is new intent with a new quote/key.
- **Acceptance:** At most one generation/reservation/provider submission per key; new intentional attempt has new key; changed request conflicts; multi-tab replay safe.
- **Tests:** concurrent HTTP/API submits, lost-response replay, payload conflict, fresh intent, shot submit/regenerate.
- **Dependencies:** Existing unique key schema/routes; audit schema before edits. **Priority P0. Backend + frontend.**
- **DoD:** all user generation entry points and documented exceptions have a verified strategy.

### V2-004 — Enforce one automatic retry for confirmed transient failures

- **Problem:** current configured cap is higher than the approved one-retry policy.
- **Areas:** `backend/app/core/config.py`; `backend/app/services/generation/service.py`; provider error classification/callback.
- **Required:** Set one retry after initial attempt on same approved provider/model/settings; permanent and exhausted failures follow approved refund policy.
- **Acceptance:** no fallback model or changed price; exactly one automatic retry; terminal failure refund idempotent; unknown outcome does not enter this retry path.
- **Tests:** transient initial failure then success, two failures, permanent failure, callback duplicate, unknown submission outcome.
- **Dependencies:** Current handler and config audit. **Priority P0. Backend.**
- **DoD:** source behavior and tests align with approved attempt count.

### V2-005 — Complete unknown-outcome reconciliation and operator resolution

- **Problem:** uncertain provider acceptance must keep credits held, but unresolved/manual review needs an operator path and user-visible state.
- **Areas:** generation state/service, provider request/status query, reconciliation jobs/operations UI, user generation detail.
- **Required:** Stop retries on ambiguous provider acceptance; persist an immediate queue item (“automatic reconciliation in progress”) linked to generation/attempt; preserve held reservation; reconcile idempotently; alert admin only after 30 unresolved minutes. Only `admin` may initially resolve; `support`/`operator` may investigate/add evidence but never settle credits. If provider cost exists but Vivid cannot deliver a usable result, refund the user within the quote and record provider spend separately as Vivid cost.
- **Acceptance:** accepted job found => attach/poll; definitive not accepted => permitted refund; inconclusive => hold/manual review; duplicate/out-of-order callback cannot reverse settlement; every resolution owner/audit-logged. Later financial correction requires a different admin. A usable result must be validated, saved to Vivid storage, and available to open/download.
- **Tests:** timeout ambiguity, delayed callback, duplicate callback, manual resolve auth/audit, no auto retry/refund.
- **Dependencies:** Provider query capabilities and named ops owner; exact allowed terminal resolutions and evidence retention. **Priority P0. Backend + operations + frontend.**
- **DoD:** no indefinite silent hold; safe recovery path documented and observable.

### V2-006 — Make cancellation truthful and settlement-safe

- **Problem:** provider cancellation can be async/too late and billable work may continue.
- **Areas:** generation service/cancel route/webhook, provider adapter, generation detail UI, credit ledger.
- **Required:** Cancel unsubmitted retry; request provider cancellation only while available; track request vs confirmed cancelled vs too-late; hold credits until final state; at 30 minutes unresolved show “under review,” create persistent admin queue item and email when configured; no refund solely due to the threshold. Admin review target is one business day; separately update the user after 24 elapsed hours including weekends/holidays.
- **Acceptance:** user sees clear final result; unresolved credits stay held; cancellation result and callbacks cannot double-charge/refund or reverse an admin decision; completed work after failed cancellation settles within approved cap; corrections are separate audited admin actions.
- **Tests:** cancel queued, in-progress request, provider says too late/already complete, callback races, zero-cost refund, partial-cost behavior once provider contract verified.
- **Dependencies:** Provider contract on billable partial work. **Priority P0. Backend + frontend.**
- **DoD:** real provider cancellation behavior verified in sandbox before paid launch.

### V2-007 — Prevent production start/budget ledger double reservation

- **Problem:** audit identified concurrent project/production starts may append duplicate budget reserve entries although task dispatch has guards.
- **Areas:** `ProductionBudgetService.reserve`, project/production start routers, scheduler.
- **Required:** Atomic single active reservation keyed by production/intent, row lock/unique invariant using existing core/Alembic architecture.
- **Acceptance:** concurrent start calls produce one active run, one reserve ledger effect and deterministic response; resume creates intentional new attempt without duplicating prior reserve.
- **Tests:** concurrent starts both routes; failed start rollback; resume/idempotent task dispatch.
- **Dependencies:** inspect schema/migration state in isolated DB before change. **Priority P0. Backend.**
- **DoD:** ledger invariant verified on disposable DB; no normal local DB assumptions.

## Epic E1 — Free launch package and paid credits (P1)

### V2-008 — Add one-time expiring trial allowance and provider-budget gate

- **Problem:** free one-video trial must remain affordable and stop when credits/budget end.
- **Required:** one-time grant, 30-day expiry, free credits spent first, eligible low-cost model only; pause free video when grant/approved budget depleted; keep editing/existing project use available.
- **Acceptance:** grant exactly once; expiry enforced; one free low-cost video; backend gates repeat/multi-tab; no grant balance => no provider enqueue.
- **Tests:** grant replay, expiry boundaries, free-first spending, cross-tab concurrency, exhausted provider budget.
- **Decision:** PD-62–PD-66 require a verified model-applicable grant or approved spend budget; one allowlisted low-cost video sized from measured cost; backend model/settings allowlist; one grant/account; verified email and abuse controls.
- **Decision extension:** PD-88 keeps one approved transient retry inside the same free-video action and counts retry cost in grant measurement.
- **Dependencies:** provider/retry/processing cost evidence, actual provider grant terms and numeric grant. **Priority P1. Backend + frontend.**
- **DoD:** one-time grant is concurrency-safe; no provider enqueue when the grant/budget gate is closed.

### V2-009 — Configure three one-time credit packs and purchase ledger

- **Problem:** launch monetization choice is one-time packs; current product IDs/prices are not configured in reviewed examples.
- **Required:** three sizes, truthful list/checkout, verified provider order callback, exact-once grants, free-first use, purchased credits no expiry subject to legal review.
- **Acceptance:** no balance grant from browser redirect; duplicate callback grants once; pricing/currency/tax disclosed; failed/abandoned checkout leaves balance unchanged.
- **Tests:** callback signature/replay, duplicate order, wrong product, currency/amount mismatch, ledger order.
- **Decision:** PD-67/68 set pack amounts/prices after material cost measurement and require one explicit launch currency after payment/legal review.
- **Dependencies:** cost evidence, pack sizes/prices, currency/tax, Polar production setup/legal review. **Priority P1. Backend + frontend + billing ops.**
- **DoD:** sandbox order/refund/callback verified; production remains gated until configuration approved.

### V2-010 — Add one free AI Director plan and cost-aware paid planning

- **Problem:** AI planning consumes model tokens; free entitlement needs an enforceable cap.
- **Required:** grant one plan per account across projects; quote subsequent plans, enforce idempotency and provider budget.
- **Acceptance:** failed planning does not consume entitlement; a valid saved plan does, even if discarded; same-intent retries do not consume twice; editing is free; the next planning run shows price and asks confirmation.
- **Tests:** free-plan concurrency, failed/retry behavior, provider usage tracking, quote consent.
- **Decision:** PD-65 grants one concurrency-safe free plan per account across projects.
- **Decision extension:** PD-86/87 consume only after a valid plan is delivered and saved; failed attempts do not consume it, successful delivery consumes it even if discarded, edits remain free, and a new run requires a quote. Retries reuse the same plan intent.
- **Dependencies:** provider/model/token cost and whether failed plans consume entitlement. **Priority P1. Backend + frontend.**
- **DoD:** cost and entitlement semantics approved.

## Epic E2 — Project, storage, editor and brand entitlements (P1)

### V2-011 — Enforce one active free project with archive semantics

- **Problem:** free project quota should be one active project; archive frees slot but keeps files/storage counted.
- **Required:** ownership-safe archive/unarchive; active quota enforcement; storage still counted; no automatic purge.
- **Acceptance:** archive frees project slot; restore rechecks quota; archived assets remain private; no automatic deletion.
- **Tests:** concurrent project create, archive/unarchive, ownership, storage accounting.
- **Dependencies:** parent audit reports no verified archive/delete route. **Priority P1. Backend + frontend.**
- **DoD:** retention and storage display clear; deletion remains explicit user action.
- **Decision:** PD-77/78 require an available active slot to unarchive and retain archived projects until user deletion, subject to legal requirements.

### V2-012 — Implement storage quota admission and explain full storage

- **Problem:** at quota, block uploads without deleting user files.
- **Required:** calculate/maintain usage, reject upload before presign/commit when limit exceeded, show usage/choices, preserve cleanup ownership controls.
- **Acceptance:** concurrent uploads cannot overshoot unboundedly; no automatic deletion; user can inspect usage and explicitly delete owned content.
- **Tests:** quota race, cross-user denial, cleanup failures, stale presigns, archive storage accounting, upload attachment racing cleanup, repeated orphan sweep.
- **Required cleanup:** create durable temporary-upload record at presign; mark attached with project linkage; after 24 hours delete only uploads proven unreferenced and never attached; if reference status is uncertain, keep the object. Project assets remain user-controlled. Validate actual contents/type/size before accepting as a usable asset or sending to a provider; on failure block attachment/use, show actionable error and allow replacement.
- **Decision:** PD-71 applies one account-wide quota across active and archived project files, shows usage and forbids automatic deletion.
- **Decision extension:** PD-74–PD-76 count persistent uploads/scenes/exports, track temporary uploads separately, validate actual size before attachment, explain/retry quota rejection, and block new storage-creating work while preserving existing access.
- **Decision extension:** PD-94/95 warn at 80/95/100%, use recoverable trash that counts toward quota, and explain the quota effect; PD-96 requires documented account media deletion and legally minimal financial/deduplication retention.
- **Decision extension:** PD-98–PD-108 require pre-presign byte reservation, actual-size/content validation before attachment, persistent-category accounting, 30-day recoverable trash, quota-gated restoration, confirmed permanent emptying, threshold-crossing dedupe, durable bounded email retries, and visible verified account-media deletion. Apply the precise acceptance rules in the launch workflow spec.
- **Dependencies:** numeric quota from measured storage/egress, retention/legal policy, S3 lifecycle, file-validation limits/scanner choice and reliable temporary-upload/reference registry. **Priority P1. Backend + frontend + storage.**
- **DoD:** private-bucket behavior verified only in approved isolated environment.

### V2-013 — Enforce free preview render cap

- **Problem:** free user receives one 420p preview/project, maximum 30 sec; current source plan allows different limits and preview still costs compute/storage.
- **Required:** server-side quota/admission, preview isolation and retention, clear exhausted state.
- **Acceptance:** exactly one eligible preview per project; max duration 30 seconds; duplicate requests single-flight; never replaces master or charges generation credits.
- **Decision:** PD-79/80 only a successfully delivered usable preview consumes the allowance; settings changes do not reset it. Add abuse safeguards for repeated failed attempts.
- **Decision extension:** PD-109 permits exactly one automatic retry for a transient failure; permanent failures are not retried and a second failure stops. A usable preview is validated, saved, and openable/downloadable by the user.
- **Tests:** concurrent preview, completed/failed retry policy, duration boundary, master pointer/status unchanged.
- **Dependencies:** hosted compute/storage budget and a documented transient/permanent error classifier. The retry count and allowance boundary are decided by PD-109. **Priority P1. Backend + frontend.**
- **DoD:** hosted render cost measured and cap agreed.

### V2-014 — Quote and charge full-quality project export

- **Problem:** full-quality export is paid by credits or paid entitlement; user must know and approve before render.
- **Required:** quote render/resolution/duration/format/storage costs and confirm; idempotent export job and status. Current audit found duplicate same-ratio export render risk.
- **Decision extension:** equivalent project + output-affecting settings reuse the active/completed export. Define canonical settings identity; allow a new render only for a new master/settings intent, with fresh quote/approval if chargeable.
- **Acceptance:** no render before approval; duplicate request reuses one job/variant; user charge bounded by approved credits; clear failed/refund path.
- **Tests:** same-ratio concurrent create, lost response replay, quote change, failure/refund and download ownership.
- **Decision:** PD-72 requires render/storage/failure/retry/delivery cost measurement and quote approval before export work.
- **Decision extension:** PD-81–PD-83 refund failed exports with no usable deliverable, preserve completed exports until explicit deletion (counting toward quota), and show output settings plus one total credit price without internal provider cost.
- **Dependencies:** export route currently synchronous per audit; worker/product contract and pricing measurements. **Priority P1. Backend + frontend.**
- **DoD:** rendering queued through existing ARQ only if implementation confirms and preserves architecture.

### V2-015 — Gate premium branding and price extras

- **Problem:** free user gets one basic kit; extra kits/premium templates are paid with displayed credit price.
- **Required:** server-side entitlements and quote/confirmation before unlock; owner-scoped asset catalog.
- **Acceptance:** free account cannot bypass lock by direct API; no charge without approval; grant refunded/reversed on failed unlock if applicable.
- **Tests:** entitlement, ownership, quote change, duplicate purchase/unlock.
- **Decision:** PD-73 requires a separate confirmed credit quote per premium kit/template; browsing/preview does not charge.
- **Decision extension:** PD-84 unlocks purchased templates account-wide only when license permits; PD-85 requires a separate quote and confirmation for each additional brand kit.
- **Dependencies:** premium catalog/content licensing and numeric per-item pricing. **Priority P1. Backend + frontend + design.**
- **DoD:** only assets with verified license/capability appear.

### V2-016 — Enforce one concurrent free video job per account

- **Problem:** UI disable is not enough across tabs/retries; free concurrency capped at one.
- **Required:** backend atomic account-level admission across standalone and project scene jobs; release slot on terminal state and reconcile stale jobs safely.
- **Acceptance:** second concurrent free job rejected before provider submission; duplicate same intent returns existing job; slot isn't double-released or stuck silently.
- **Tests:** multi-tab concurrent submissions, job state races, stale reconciliation, paid user unaffected by free cap.
- **Dependencies:** account tier/entitlement projection and generation state. **Priority P1. Backend.**
- **DoD:** idempotency and concurrency share safe database/Redis/queue semantics; no frontend-only control.

## Epic E3 — Product UI and measurement (P2)

### V2-017 — Add understandable usage, quote and limit explanations

- **Required:** show current credits, free-credit expiry, reserved vs charged vs refunded, storage usage/quota and 80/95/100% warnings, job concurrency, preview/export/branding caps, next eligible retry time, and next action in plain language. In-app and configured/enabled email alerts must be durable and deduplicated to avoid spam.
- **Acceptance:** no mock provider costs/telemetry; quote estimate accuracy clearly identified; screen reader/accessibility states.
- **Tests:** response mapping for success/failure/uncertain/limit; responsive and keyboard checks.
- **Dependencies:** verified backend response fields. **Priority P2. Frontend.**

### V2-018 — Build actual cost reconciliation and pricing review report

- **Required:** reconcile provider invoice/usage records, Modal runtime estimates, failed attempts, storage/egress/rendering, Director and payment fees; report variance per generation and cohort.
- **Acceptance:** every amount has source + estimate/actual provenance; no mixing provider spend with customer credit charge; review after 100 paid generations and monthly; alert on overrun budget.
- **Tests:** duplicate invoice import, variance calculations, unmatched generation, estimate vs actual; no user-credit mutation from provider invoice import.
- **Decision:** PD-69/70 require blocking unsafe quotes and atomic per-generation plus per-account daily exposure limits. No quote when provider cost cannot be safely bounded; offer a lower-cost supported option or unavailable state.
- **Decision extension:** PD-89–PD-93 set the operations-timezone reset, combined generation+Director daily cap, conservative upper-bound reservation, block-new-submissions behavior and user-visible next-try time without internal budget disclosure. PD-97 adds durable, deduplicated in-app/email usage alerts.
- **Dependencies:** provider account exports, hosted billing data, metric definitions, numeric exposure caps and reset timezone. **Priority P2. Backend + finance/ops.**

## Excluded/future tickets

Do not create implementation tickets from Stitch-only teams/seats, API-key/outgoing-webhook, provider-cost dashboard, camera/offline ingest, or subscription screens. Product owner explicitly excluded these from launch until separately approved and supported by working APIs. Keep them future/design-only; Stitch must not make mock controls appear functional.
# Execution log — 2026-12-06

This section records implementation and verification evidence. It does not
replace the tickets above; it says which of them are moving and what the
runtime actually proved.

## Environment checkpoint

- Repository `C:\Users\SAMSUNG\Documents\Vivid-Gen-V2`, branch
  `codex/performance-integration-clean`, HEAD `f3054c75c58bfb4faffa800772f7057fcfe99d60`.
- Docker Desktop daemon reachable (server 29.0.1); only the isolated test
  services were started from `backend/docker-compose.test.yml`
  (`backend-test-postgres-1` on 127.0.0.1:55432, `backend-test-redis-1` on
  127.0.0.1:56379). Port 5432 and the application stack were not touched.
- Test DB was empty (tmpfs) and migrated with `alembic upgrade head` to
  `0019_asset_image_key_unique` before any test ran.
- Baseline full backend suite: `464 passed, 5 failed, 6 skipped` (79s); the 5
  failures are the pre-existing ones listed below.

## Completed and verified

### V2-019 — Locking reads must refresh the committed row (P0, verified)

- **Defect:** sessions are created with `expire_on_commit=False`, and
  `GenerationRepository.get_for_update` used a plain `select(...)`. A second
  locking read in the same session returned the cached instance, so every
  "re-read under the row lock" guard saw pre-commit state. A worker that
  should have observed a committed user cancellation instead overwrote it with
  `processing`.
- **Fix:** `get_for_update` and `get_by_provider_request_id_for_update` now use
  `execution_options(populate_existing=True)`.
- **Evidence:** `backend/tests/integration_recovered/test_fake_generation_safety.py::test_cancel_during_in_flight_submission_records_provider_request`
  failed before the fix (row ended `processing`) and passes after it.

### V2-020 — Persist an accepted submission when cancellation races the provider call (P0, verified)

- **Defect:** `submit_queued` returned without writing anything when the row was
  no longer `queued`, discarding a provider request id the callback needs.
- **Fix:** when the row is `cancellation_requested` and the provider accepted the
  submission, persist `provider_request_id`, `started_at`, retry/model evidence,
  mark `cancellation.provider_contacted`, release the claim, and keep the row
  non-terminal. No refund and no provider cancel call in this slice.
- **Evidence:** `backend/tests/test_provider_cancellation_settlement.py::test_submit_queued_persists_accepted_submission_when_cancel_races`
  and the real-PostgreSQL race test named above.

### V2-021 — Unsubmitted-cancellation settlement must prove nothing was submitted (P0, verified)

- **Defect:** `_settle_unsubmitted_cancellation` refunded whenever
  `provider_request_id` was NULL. A crash after provider acceptance but before
  the id write leaves exactly that shape.
- **Fix:** the method re-locks the row and refuses to settle when a
  `SUCCEEDED` attempt exists or a submission claim is still active; the
  preconditions are checked inside the settling transaction.
- **Evidence:** four contract tests in `tests/test_provider_cancellation_settlement.py`
  (`..._refunds_when_no_submission_evidence`, `..._refuses_when_attempt_succeeded`,
  `..._refuses_while_submission_claim_active`, `..._refuses_with_provider_request_id`).


### V2-024 — Repeatable isolated test environment (verified)

- Test Postgres/Redis start from `backend/docker-compose.test.yml`; the tmpfs
  database is migrated with the established Alembic chain. No application
  service was started and port 5432 was never used.

## Open tickets added by this review

### V2-025 — Scheduler query-shape regression (P1, confirmed failing test)

- `tests/integration/test_scheduler_query_counts.py::test_scene_completion_query_shape_does_not_grow`
  and `::test_voice_completion_query_shape_does_not_grow` fail on 7 statements
  vs the asserted 6. This is a performance regression signal, not a settlement
  defect; keep it separate from generation/cancellation work.
- **Next:** identify the extra statement, decide whether the bound or the code
  is wrong, and fix the cause. Do not raise the expected number without evidence.

### V2-026 — Production config guard misses an unsafe override (P1, confirmed failing test)

- `tests/test_production_config.py::test_production_config_rejects_unsafe_defaults[override2]`
  does not raise. Determine which unsafe default escaped validation and fix the
  validator; do not relax the test.

### V2-027 — RLS recovered test fails (P1, needs reproduction)

- `tests/integration_recovered/test_rls_recovered.py::test_rls_hides_other_user_rows_and_allows_system_context`
  fails against the isolated DB. Determine whether this is a real isolation
  defect or environment/schema drift before changing code.

### V2-028 — Postprocessing crash recovery test fails (P1, needs reproduction)

- `tests/integration_recovered/test_worker_recovery_recovered.py::test_postprocessing_worker_crash_is_reenqueued`
  fails. Confirm whether the sweep re-enqueue contract regressed or the test
  depends on timing/environment.

### V2-029 — Manual shot submit/regenerate idempotency (P0, confirmed gap)

- `MovieService.submit_shot` / `regenerate_shot` have no lock or idempotency key;
  two concurrent requests can create two generations and two reservations.
- **Acceptance:** concurrent calls for one shot create at most one generation
  and one reservation; a genuine retry after a terminal state is allowed and
  produces a new version.
- **Tests:** real-PostgreSQL concurrent calls with the fake provider, asserting
  one generation row and one `GENERATION_RESERVATION` ledger row.

### V2-030 — Project and workflow creation replay protection (P1, confirmed gap)

- `createProject` and workflow preset routes create a project (and sometimes a
  plan job) per request with no idempotency key. Replays duplicate user data and
  planning compute.
- **Acceptance:** a replayed create returns the original project; a changed
  payload with the same key conflicts; a new intent creates a new project.
- **Note:** no credits are double-charged on this path today; the cost is
  duplicate planning/model work and confusing duplicate projects.

### V2-031 — Export duplicate-render single-flight (P1, confirmed gap)

- `ExportService` reuses only a completed matching variant; there is no unique
  `(project_id, aspect_ratio)` constraint and no in-flight reuse, so concurrent
  or replayed exports can run FFmpeg twice and write duplicate objects.
- **Acceptance:** concurrent same-ratio exports share one variant/render; a
  replay reuses the result; failed renders can be retried intentionally.

### V2-032 — Webhook duplicate/out-of-order verification on Postgres (P1, needs tests)

- Source has unique `WebhookEvent`s and terminal-row guards; runtime ordering and
  duplicate proof for completion-after-cancellation exists only for the fake
  provider path. Add deterministic real-DB tests for delayed completion,
  duplicate delivery and cancel-then-complete ordering before calling webhook
  handling verified.

### V2-033 — Recover lost unsubmitted-cancellation jobs (P0, implemented and verified)

 - **Decision:** D1/PD-44 approves safe automatic settlement after a configurable
  60-minute minimum; do not ask for this approval again absent new safety evidence.
- **Implementation:** `cancellation_requested` is in the stuck scan. The sweep
  calls the existing row-lock settlement path only when request age passes the
  threshold; it is clamped to 60 minutes and at least the active submission-claim
  lease. In the same locked transaction it rechecks state, timestamp, provider
  ID, live claim, and succeeded attempt.
- **Audit:** refund metadata records `settled_by="reconciliation_sweep"`; the
  existing idempotent ledger refund and terminal status prevent duplicate release.
- **Evidence:** scheduler/service unit coverage and
  `backend/tests/integration_recovered/test_cancellation_expiry_recovered.py`
  run concurrent sweeps against isolated PostgreSQL and verify one refund.
- **Evidence:** focused safety group passed (48 tests); related credit/worker/
  webhook group passed (56 tests). The full backend suite ran: 470 passed,
  6 skipped, 4 failed. The failures are in scheduler query-count (2), RLS
  isolation (1), and worker-recovery event-loop setup (1); they were not changed
  as part of D1.
- **Linked:** V2-006, V2-019, V2-020, V2-021. D1's isolated concurrency
  verification passed; full-suite status is not clean.

### V2-034 — Unknown-outcome operator resolution (P0, ready; needs evidence detail)

- PD-21/PD-28 and PD-40/PD-41 settle hold-and-review, admin-only initial
  resolution, immediate persistent queue, and 30-minute admin alert. Remaining:
  evidence schema, notification delivery/retry, and exact state enum. Support/
  operator may investigate but cannot settle credits.

### V2-035 — Brand-kit edit action gap (P2, confirmed product gap)

- Backend has GET-one/PATCH; the frontend action module exposes only
  list/create/delete. Expose edit only for fields the backend actually validates.

### V2-036 — Library search/filter/sort contract (P2, confirmed product gap)

- Generation and project list endpoints accept only limit/offset; library UIs
  show search/filter controls. Add a server contract before wiring controls, or
  mark the controls unsupported.

### V2-037 — Settle partial multi-scene production from the accepted quote (P0, approved; not implemented)

- Preserve scenes that are validated, stored and accessible; refund unavailable work.
- Charge completed scenes only if the accepted quote explicitly lists per-scene
  prices. If it does not, pause settlement, hold unsettled credits, and open an
  audited review. Ask the user to approve a clearly priced partial quote or
  choose a refund; never charge partial work without approval.
- Keep provider spend separate from user-credit charges; settle idempotently and
  stay within the accepted quote. **Backend + frontend.** Add explicit pending-
  review/settlement response fields, a quote-confirmation flow, a refund choice,
  and audit evidence for the user's choice and resulting ledger movement.
- PD-46: usable scenes remain openable/downloadable during review. Partial quote
  covers only completed usable scenes, uses a versioned published scene-price
  list, shows line items, and is capped by the original quote. Retries require
  separate quotes. If the user chooses refund, or does not respond within 7 days
  after receiving a valid prompt, refund all production credits charged/held and
  preserve usable scenes. A late acceptance cannot charge or reopen a settled
  production. Record prompt delivery, deadline, reminders, price-list version,
  choice and exact-once ledger settlement. Reminder cadence/receipt evidence
  are approved by PD-47: reminders on day 3 and one day before expiry; the clock
  begins only when the offer is durably saved and accessible in the correct
  user's account; email is optional reminder delivery. Freeze exact prices and
  version into the offer; acceptance and timeout refund use one atomic,
  server-time state transition.
- PD-48 closes those policy gates: admin-only financial approval (support/
  operator investigation only), one-business-day review-start target, acceptance
  strictly before expiry, 15-minute persistent escalation if the offer remains
  unavailable, and pending/idempotent refund retries. Report refund complete
  only after ledger confirmation.
- PD-49 defines review start as an admin accepting the case and recording an
  action/actor/time; a missed one-business-day target escalates to the backup/
  lead without settling. Use bounded exponential offer retries with stable
  identity; unresolved offer-save and refund failures escalate at 15 minutes.
  Keep refund pending until ledger confirmation and preserve usable-scene access.
  PD-50 selects separately configurable offer/refund retry policies with four
  attempts (0, 1, 4, 11 minutes), escalation at 15 minutes, and no automatic
  retries after escalation; an admin must trigger further idempotent/audited
  attempts. Initial review records an actionable next step. Notify the user at
  missed review target, meaningful changes and settlement. Alert recipients/
  channels and verified notification behavior remain open.
- PD-51–PD-53: backend-only deterministic quote calculation from explicit
  model/duration/resolution/billable-setting catalog entries; reject unsupported
  combinations; ceil each scene to whole credits before summing.
- PD-54: append refund reversals linked to original scene charges and settlement;
  preserve original ledger rows and make replay idempotent.
- PD-55–PD-58: persistent unassigned queue, audited admin acceptance/review
  action, operations-timezone business calendar, explicit guarded states and
  evidence-based resolution (record unavailable evidence as unavailable).
- PD-59–PD-61: durable deduplicated notification work through existing workers;
  immutable catalog versions and explicit correction history; retain necessary
  financial/deduplication evidence subject to legal retention review.

## Status of the original tickets

- **V2-001/V2-002 (quote + confirmation):** implemented in source; stale-quote
  rejection is covered by `assert_credit_approval`, not yet verified end-to-end.
- **V2-003 (standalone idempotency):** backend ready, frontend still omits the
  header — ready to implement; PD-20 settles the semantics.
- **V2-004 (one retry):** needs a check against `max_generation_retry_attempts`
  and the unknown-outcome path; not started.
- **V2-005 (unknown outcome):** blocked by V2-034/D2.
- **V2-006 (cancellation):** settlement hardening and D1 lost-queue recovery
  implemented; focused tests pass; full backend run has four failures tracked
  separately (two scheduler query-count, one RLS, one worker-recovery).
- **V2-007 (budget double reserve):** not started; needs a real-DB concurrency test.
- **V2-008–V2-018:** unchanged; several need numeric product decisions (PD-02,
  PD-03, PD-12, PD-15, PD-16) before implementation.

## Decision register (open)

- **Unknown-outcome evidence/notification contract:** PD-40/PD-41 decide roles,
  immediate queue creation and 30-minute alerting. Define evidence schema,
  notification failure retry and audit retention in V2-034.
- **Partial production quote without per-scene prices:** preserve accessible
  scenes and do not invent partial charges; define exact admin/user ledger
  handling in V2-037.
