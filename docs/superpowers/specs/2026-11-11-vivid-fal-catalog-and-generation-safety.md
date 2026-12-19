# Vivid Gen V2 — Fal Catalog and Generation Safety Specification

Status: **Approved design baseline — implementation not authorized**
Scope: document-only planning; the user approved this design baseline, but no ticket publication, PoC, implementation, migration, provider call, commit, or deployment is authorized.

## Evidence boundary

This document separates repository observations from target behavior. The current worktree is intentionally dirty; the paths and symbols below were inspected without changing application code. Existing local database observations are not production evidence.

## Repository-grounded facts

The following are source observations, not completion claims:

- `backend/app/services/providers/fal/catalog.py:10-64,119-132` defines the runtime model map. It contains disabled Fal `wan-2.5` and Modal-hosted Wan entries; `models_for_type()` filters only the `enabled` field. Pricing entries are snapshots and do not contain a verified-evidence record.
- `backend/app/services/providers/registry.py:17-55` lazily resolves `fake`, `fal`, and `modal`; it proves provider construction/configuration checks, not that Modal is quarantined from new work.
- `backend/app/services/generation/service.py:536-635,706-730` records provider failures and can select a fallback chain; `cancel()` refunds and marks `CANCELLED` without provider cancellation confirmation. These are current gaps, not target behavior.
- `backend/app/services/generation/pricing.py:13-76` computes estimates and explicitly labels Modal runtime estimates as non-invoice estimates; it does not establish current Fal prices or an external provider spend cap.
- `backend/app/webhooks/fal.py` verifies and deduplicates Fal events before finalization; hosted replay/latency behavior remains unverified.
- `backend/app/services/storage/s3.py:44-66,103-141` issues private presigned URLs, checks object size before download, and scopes deletes; direct presigned PUT does not prove magic-byte validation before storage.
- `backend/app/jobs/cleanup.py` removes old `WebhookEvent` rows; comprehensive orphan-object cleanup is not demonstrated.
- `backend/docker-compose.test.yml:6-17,18-33` documents isolated Postgres on 55432 and Redis on 56379. `backend/tests/integration_recovered/conftest.py:18-45` reads `TEST_DATABASE_URL`, overrides `DATABASE_URL`, and skips without it. No test was run for this review.
- `backend/pyproject.toml:5-10` defines pytest configuration and integration marker. `frontend/package.json:7-25` defines the frontend scripts. `.github/workflows/frontend-quality.yml:26-28,63-66` runs typecheck/unit and build/e2e in CI.

No repository file inspected here proves production pricing, rights approval, backup restoration, alert activation, or hosted provider behavior.

## Current behavior and target

V2 uses FastAPI/Alembic in `backend/`, Next.js/Prisma auth in `frontend/`, PostgreSQL/Redis/ARQ, Fal callbacks, private S3-compatible storage, project/DAG orchestration and FFmpeg. `backend/app/services/generation/service.py` currently contains cancellation and provider-error fallback paths that can refund/terminate or select another model before provider outcome and user approval are proven. `backend/app/services/providers/fal/catalog.py`, `backend/app/orchestration/executor.py`, the provider registry, and `frontend/src/components/projects/plan-review.tsx` still contain Modal/Wan references. The fake provider currently demonstrates a delayed successful fixture path, not all required failure states. Presigned uploads allowlisted by browser content type are not, by themselves, proof of magic-byte or pre-storage size validation. `backend/app/jobs/cleanup.py` proves webhook-record cleanup, not comprehensive orphan-S3 cleanup.

These are gaps to verify and fix through separate tickets; they are not claims that production is ready.

## Architecture and provider policy

The backend, version-controlled catalog is authoritative for active model identity, endpoint/version, capabilities, availability, pricing evidence and validation. The frontend consumes a typed safe response and owns no pricing authority. Database mirrors, if required, are additive and never override the catalog; historical generations retain immutable snapshots.

- **Fal** is the only active live provider. A model is paid-submission eligible only when official endpoint/version, billing unit/formula, bounded inputs, maximum cost, retry billing and commercial-rights evidence are recorded and current.
- **Modal-hosted Wan** is removed from new choices, routing and fallback. Historical Modal provider/model/billing data and the minimum callback/reconciliation support for old work remain readable. A Fal-hosted Wan model (for example the current `wan-2.5` entry) is treated as a Fal model, not as Modal legacy: it may be enabled for new work only after independently satisfying the same endpoint/version, capability, bounded-cost, safety, pricing and commercial-rights gates. Incomplete evidence keeps it discoverable with an explicit status but blocks paid submission.
- **MuAPI** is fully deferred: no key, calls, adapter, budget or configuration.
- **Fake** is deterministic, isolated and non-billable. It cannot prove provider pricing, rights or external callback contracts.
- No internal reservation is an external provider cap. Unbounded or stale cost evidence fails closed; every integer reservation increase requires renewed approval.

## Catalog contract and discoverability

The typed catalog response includes stable V2 ID, provider, pinned endpoint/version, workflow compatibility, accepted inputs/outputs, validated settings and limits, availability/entitlement state, pricing unit/formula/assumptions, bounded maximum and quote validity, evidence source/date/status, quality/reliability evidence, recommendation rationale, limitations and submission-block reasons. Compatible models remain visible with explicit evidence labels even when evidence is incomplete (revised D34); visibility never implies paid eligibility. Model recommendations are deterministic and explainable, not an opaque LLM decision.

## Generation, billing and failure lifecycle

`quote → explicit approval/max → atomic reservation → idempotent enqueue → pinned submission → verified callback/result → private output finalization → capture/release`. Quotes, endpoint/version, settings, approval, attempts, callbacks, provider request IDs, reservation/release/capture/refund records, provenance and actual-cost metadata are immutable support evidence.

- Retries preserve the pinned model/settings and are bounded to safe transient errors.
- A failed or unavailable model never silently triggers another provider/model in any API, ARQ worker, or callback path. Replacement requires explicit customer approval, a fresh quote, and renewed approval for any integer-credit increase; absent approval, the job pauses or fails without submission.
- A replacement pauses the job and requires explicit approval, a new quote, and renewed approval for any integer-credit increase. Original and replacement decisions are both audited.
- Cancellation has distinct `requested`, provider-confirmed, failed, unknown/reconciliation and terminal states. A request alone never releases credits. Unknown outcome holds the reservation until reconciliation; late/duplicate events are safe no-ops.
- Success captures verified actual cost and releases unused reservation. Eligible failure/cancel releases exactly once. Provider overage is an internal reconciliation incident, never a silent customer charge.
- Account deletion revokes access immediately, marks active jobs deletion-pending, queues idempotent cleanup/reconciliation, and prevents late callbacks from restoring access or recreating assets.

Paused reservations expire after 24 hours with immediate in-app notification and a two-hour warning; release is exactly once and no indefinite extension is allowed. Email is optional except for security/account-recovery/legal/purchase communications.

## Media, storage and retention

The first capability slice accepts authenticated user uploads only: validate ownership, real content signature/format, size, duration/resource bounds and model compatibility before processing; reject and clean rejected objects. Completed owned outputs are reusable without regeneration charges while retained, with immutable source/output separation and provenance. Retention durations, legal exceptions and deletion policy require human approval; no values are invented here. Orphan discovery, retryable deletion, failure metrics and audit records are required.

## First capability and no-cost proof

The representative PoC is the existing image-to-video path traced through FastAPI, ARQ/Redis, PostgreSQL, provider registry, callbacks, storage and frontend. The fake provider must deterministically cover success, transient/permanent failure, duplicate/late/stale/invalid callbacks, missing output, cancellation-like and unknown outcomes, bounded retry, reservation/capture/release/refund, ownership and rollback. It uses `backend/docker-compose.test.yml`, `TEST_DATABASE_URL` and `REDIS_URL`; it never calls Fal, MuAPI or Modal.

The first new capability is upload-only, user-selected clipping: validated upload → candidate segments → bounded vertical FFmpeg clips → owned reusable assets → review/download. URL/YouTube imports require a later SSRF, redirect, DNS/IP, media, quota and licensing review. Capability order is clipping/shorts, then audio/music, then multi-image editing (maximum three validated references initially).

## Operations and readiness evidence

Required signals include queue age/backlog, worker heartbeat, provider outcomes/latency, webhook lag/rejection, stuck jobs, credit/provider-cost drift, storage growth/cleanup, auth/email failures, and backup creation plus verified restore. Each alert needs a signal, threshold, window, severity, owner, runbook, escalation and closure rule; thresholds, owners, SLOs and retention/legal choices are human decisions. Production billing, hosted callbacks, provider permissions, backups/restore and alerts remain separate gates.

## Evidence matrix

| Area | Verified in repository | Partial / missing | Not yet verified |
|---|---|---|---|
| Auth/ownership | Better Auth/Prisma boundary; owner checks in API patterns | Full account-deletion lifecycle | Hosted auth deployment behavior |
| Jobs/callbacks | Fal signature/timestamp and webhook-event idempotency; ARQ/Postgres seams | Cancellation uncertainty, model fallback, exhaustive fake scenarios | Hosted callback replay/latency |
| Credits | Reservation/ledger services and recovered race/duplicate tests present | Full provider overage, unknown-outcome and every-path exactly-once proof | Production reconciliation |
| Upload/storage | Private scoped S3 presigns and signed downloads | Magic-byte/size-before-processing and orphan cleanup | AWS policy/lifecycle execution |
| Migrations | Alembic history and Prisma ownership are documented | Catalog mirror consistency plan | Hosted migration/restore |
| Frontend | Existing forms, project pages and status components | Unified quote/progress/failure journey and responsive edge cases | Browser journey after implementation |
| Operations | Cleanup job and deployment configuration exist | Alerts, runbooks and verified restore evidence | Production monitoring/backup |

## Exact decision traceability (D1–D52)

Mappings below use only decisions recoverable from the approved register. Where an original question/round mapping is unavailable, the table says `mapping unavailable`; no interview round is inferred.

| ID | Original mapping | Approved meaning | Status | Spec / ticket | Acceptance evidence |
|---|---|---|---|---|---|
| D1 | mapping unavailable | Backend/server owns model catalog | Preserved | Catalog / T04 | Typed API and no frontend authority |
| D2 | mapping unavailable | Fal primary; any MuAPI evaluation is superseded/qualified by D21 | Superseded/qualified by D21 | Provider / T02 | No MuAPI dependency |
| D3 | mapping unavailable | Capability order: clipping, audio/music, multi-image | Preserved | First capability / T08,T11,T12 | Ordered gates |
| D4 | mapping unavailable | Server quote, revalidation and approval for material changes | Preserved | Lifecycle / T05 | Stale quote blocks |
| D5 | mapping unavailable | Hosted generation only; no local inference | Preserved | Out of scope / T01 | No desktop runtime |
| D6 | mapping unavailable | Backend version-controlled catalog authority | Preserved | Catalog / T04 | Catalog consistency check |
| D7 | mapping unavailable | Every integer-credit increase requires approval | Preserved | Lifecycle / T05 | One-credit increase test |
| D8 | mapping unavailable | Explicit maximum approved spend for non-binding estimates | Preserved | Provider / T05 | Submission blocked over max |
| D9 | mapping unavailable | Clipping/shorts first | Preserved | First capability / T08 | Dependency order |
| D10 | mapping unavailable | MuAPI docs/mocks only; no paid benchmark | Superseded by D21 | Provider / T02 | No MuAPI call |
| D11 | mapping unavailable | Retry pinned model then pause for approval | Preserved | Lifecycle / T06 | Retry/replacement tests |
| D12 | mapping unavailable | Fail closed without bound; approved legacy exception reconciles overage | Preserved | Provider / T05,T10 | Incident path |
| D13 | mapping unavailable | Catalog mirrors additive and never override authority | Preserved | Catalog / T04 | No startup mutation |
| D14 | mapping unavailable | Reliability/security/billing gate before new capability | Preserved | T03,T05,T06,T08,T11,T12 | Gate checklist |
| D15 | mapping unavailable | Maximum three validated multi-image references | Preserved | Media / T12 | Server count/ownership tests |
| D16 | mapping unavailable | Commercial rights verified; preserve MIT notices | Preserved | Catalog / T07 | Rights evidence |
| D17 | mapping unavailable | Fixed verified cost bounds required for Fal submission | Preserved | Provider / T05 | Bounded quote |
| D18 | mapping unavailable | MuAPI contract compatibility only by mocks/non-billable evidence | Superseded by D21 | Provider / T02 | No live adapter |
| D19 | mapping unavailable | Bounded upload-only clipping slice | Preserved | First capability / T08 | FFmpeg/ownership tests |
| D20 | mapping unavailable | Owned outputs reusable without regeneration charge | Preserved | Media / T08,T09 | Provenance/reuse test |
| D21 | mapping unavailable | MuAPI deferred; Fal sole live provider | Preserved | Provider / T02 | No MuAPI config/call |
| D22 | mapping unavailable | Upload-only first; URL/YouTube deferred | Preserved | First capability / T08 | SSRF out of scope |
| D23 | mapping unavailable | Retention/deletion explicit; no invented periods | Preserved | Media / T09 | Human policy gate |
| D24 | mapping unavailable | Catalog inconsistencies fail closed per model | Preserved | Catalog / T04,T07 | Isolated disable |
| D25 | mapping unavailable | Clipping test gate before advancing | Preserved | T08 | Required suite |
| D26 | mapping unavailable | Curated launch set | Preserved | Catalog / T07 | Reviewed entries |
| D27 | mapping unavailable | Evidence-based portrait labels | Preserved | Catalog / T07 | Official source |
| D28 | mapping unavailable | Rights-cleared previews or abstract cards | Preserved | Catalog / T07 | Provenance record |
| D29 | mapping unavailable | Revalidate before enabling; no startup mutation | Preserved | Catalog / T07 | Review record |
| D30 | mapping unavailable | Deterministic explainable recommendation | Preserved | Catalog / T04,T07 | Rationale in response |
| D31 | mapping unavailable | Provisional scores visibly distinct | Preserved | Catalog / T07 | Sample/rubric field |
| D32 | mapping unavailable | Minimum quality sample/rubric predefined | Preserved | Catalog / T07 | Review policy |
| D33 | mapping unavailable | Feedback is one signal, not sole ranking | Preserved | Catalog / T07 | Measurement plan |
| D34 | mapping unavailable | **Revised:** incomplete-evidence models remain discoverable with labels; paid gates enforced | Preserved | Catalog / T04,T07 | Explore ≠ submit |
| D34-original | mapping unavailable | Incomplete evidence hides model | Superseded | History only | Not implemented |
| D35 | mapping unavailable | Versioned catalog review record | Preserved | Catalog / T07 | Auditable change |
| D36 | mapping unavailable | Provider outage fails closed with approved alternatives only | Preserved | Lifecycle / T06,T10 | No silent provider switch |
| D37 | mapping unavailable | Paused jobs show reason, timer, alternatives and actions | Preserved | Lifecycle / T06,T14 | Browser state |
| D38 | mapping unavailable | Mobile advanced settings bottom sheet | Preserved | UX / T13,T14 | Responsive check |
| D39 | mapping unavailable | Truthful workflow stages, no fake percentage | Preserved | UX / T13,T14 | Stage assertions |
| D40 | mapping unavailable | Static fallback and semantic label for motion | Preserved | UX / T13,T14 | Reduced-motion check |
| D41 | mapping unavailable | Configurable retention requires approval | Preserved | Media / T09 | No default legal claim |
| D42 | mapping unavailable | Queued idempotent deletion and immediate revocation | Preserved | Media / T09 | Replay test |
| D43 | mapping unavailable | Owned alerts and runbooks | Preserved | Operations / T10 | Fields/links present |
| D44 | mapping unavailable | Staged rollout and rollback | Preserved | All / T07,T10 | Per-model disable |
| D45 | mapping unavailable | Reservations held during uncertain cancellation | Preserved | Lifecycle / T06 | Unknown-state test |
| D46 | mapping unavailable | Active-job deletion-pending handling | Preserved | Media / T09 | Late callback no-op |
| D47 | mapping unavailable | Mandatory alert signals | Preserved | Operations / T10 | Signal inventory |
| D48 | mapping unavailable | No-cost fake-provider PoC | Preserved | PoC / T03 | Isolated test stack |
| D49 | mapping unavailable | First catalog vertical slice | Preserved | Catalog / T04 | One form end-to-end |
| D50 | mapping unavailable | Specification approval before implementation | Preserved | Approval gate | Explicit approval |
| D51 | mapping unavailable | Preserve historical snapshots and provenance | Preserved | Lifecycle / T05,T09 | Immutable record test |
| D52 | mapping unavailable | No paid provider actions during discovery | Preserved | T01,T02,T03,T04,T05,T06,T07,T08,T09,T10,T11,T12,T13,T14 | Call audit |

## Approval gate and unresolved decisions

The specification is **explicitly approved as a design baseline**. Human decisions remain: retention/legal periods and exceptions; alert owners, thresholds, SLOs and escalation; commercial-use evidence approval per model; whether any legacy Modal reconciliation exception is permitted; and any paid Fal benchmark budget. This approval does not approve ticket publication, the PoC, implementation, or paid provider activity.
