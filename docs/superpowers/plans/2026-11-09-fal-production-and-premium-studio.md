# Fal Production and Premium Studio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move all new Vivid Gen production generation to a reviewed, version-pinned Fal catalog while preserving legacy Modal compatibility, enforcing auditable credit safety, and delivering the approved premium studio experience.

**Architecture:** FastAPI remains authoritative for model availability, compatibility, pricing, generation state, reservations, callbacks, and reconciliation. Next.js owns authenticated presentation and user approval flows; Prisma remains limited to `auth`. Legacy Modal records remain readable and recoverable but are excluded from new routing.

**Tech Stack:** FastAPI, SQLAlchemy/Alembic, PostgreSQL/RLS, Redis/ARQ, Fal callbacks, S3, Next.js, Better Auth/Prisma, Tailwind/UI primitives, existing metrics and test infrastructure.

**Spec:** `docs/PRODUCTION_ROADMAP.md` and the approved Grill Questions 1–36 consolidated specification in the task conversation.

## Global Constraints

- New production jobs use Fal only; Modal is legacy-only.
- Never silently change provider, model version, settings, audio, quality, or approved spend.
- Reserve credits before submission; settle or release exactly once.
- Two automatic retries maximum, only for temporary errors, using the pinned model/settings.
- Paused reservations expire after 24 hours; warn two hours before release.
- Default audio is silence and audio is independently validated and priced.
- Keep auth ownership in Prisma and product ownership in FastAPI/Alembic `core`.
- Preserve existing working changes, migrations, Docker volumes, backups, and stashes.
- Keep paid production and live billing fail-closed until hosted verification is complete.
- Every visual enhancement needs a static fallback, reduced-motion behavior, and lazy loading where heavy.

## Review Focus

- Duplicate provider callbacks or worker retries must not settle or release credits twice.
- A price or catalog-version change between estimate and submission must force renewed approval.
- A paused job must not lock credits indefinitely or switch models without approval.
- RLS and signed downloads must not expose another user's project, asset, generation, or export.
- Provider progress must never be represented as invented percentage completion.

## Baseline evidence

- Commit `c6727b7` is pushed to `origin/main`.
- Backend suite previously passed `38 passed, 4 skipped`.
- Frontend typecheck and lint previously passed; lint has only existing image/polling warnings.
- Local V2 health endpoints returned 200 on ports 8001 and 3001.
- Local Alembic head is `0014`; hosted migration/provider/billing state remains unverified.
- Untracked `.venv`, `.tools`, archives, backup dump, reverse-engineering files, and third-party assets are preserved and excluded from implementation commits.

---

### Ticket P0-01: Central generation state machine

**Dependencies:** None.

**Files:**
- Modify: `backend/app/core/constants.py`, `backend/app/services/generation/service.py`, `backend/app/webhooks/fal.py`, `backend/app/jobs/generation.py`, `backend/app/scheduler/tasks.py`
- Test: `backend/tests/test_generation_state_machine.py`

**Interfaces:**
- Produce a single transition function such as `transition_generation(session, generation_id, target_state, *, reason, actor) -> Generation`.
- Reject illegal transitions and record safe transition reasons.

- [ ] Define legal states: `draft`, `awaiting_approval`, `queued`, `submitting`, `generating`, `processing`, `retrying`, `paused`, `completed`, `failed`, `cancelled`, `expired`.
- [ ] Write tests for legal transitions, terminal-state guards, cancellation, expiry, and duplicate terminal callbacks.
- [ ] Implement the central transition guard and route existing handlers through it.
- [ ] Run `..\\.venv\\Scripts\\python.exe -m pytest -q tests/test_generation_state_machine.py`.

### Ticket P0-02: Versioned Fal catalog and compatibility resolver

**Dependencies:** P0-01.

**Files:**
- Modify: `backend/app/services/providers/fal/catalog.py`, `backend/app/services/generation/capabilities.py`, `backend/app/routers/models.py`, `backend/app/services/generation/pricing.py`
- Create: `backend/app/services/providers/fal/catalog_service.py`
- Test: `backend/tests/test_fal_catalog.py`

**Interfaces:**
- Produce `resolve_model(generation_type, quality_tier, settings) -> ResolvedModel` containing endpoint, exact version, capabilities, price snapshot, and catalog version.

- [ ] Add explicit catalog and endpoint-version fields with reviewed enabled/disabled status.
- [ ] Validate duration, resolution, audio, workflow, and provider availability server-side.
- [ ] Test unavailable models, unsupported settings, version pinning, and deterministic tier selection.
- [ ] Run focused catalog and pricing tests.

### Ticket P0-03: Approval, pricing snapshot, and credit reservation lifecycle

**Dependencies:** P0-01, P0-02.

**Files:**
- Modify: `backend/app/services/credits/service.py`, `backend/app/repository/credits.py`, `backend/app/models/credit.py`, `backend/app/routers/credits.py`, `backend/app/services/generation/service.py`
- Create: additive Alembic migration for approval/reservation metadata only if current tables cannot represent it
- Test: `backend/tests/test_credit_lifecycle.py`

**Interfaces:**
- Produce `reserve_generation_credits(...)`, `settle_generation_credits(...)`, `release_generation_credits(...)`, each idempotent by generation/reservation key.

- [ ] Write concurrency tests for reservation, duplicate settle, duplicate release, cancellation, and provider failure.
- [ ] Add approved cost/model/settings/catalog snapshots.
- [ ] Revalidate price and balance immediately before provider submission.
- [ ] Implement exactly-once settle/release with auditable ledger rows.
- [ ] Run focused credit tests and the recovered integration suite against a disposable database.

### Ticket P0-04: Retry, pause, replacement approval, and reservation expiry

**Dependencies:** P0-01, P0-02, P0-03.

**Files:**
- Modify: `backend/app/orchestration/provider_errors.py`, `backend/app/services/generation/service.py`, `backend/app/scheduler/tasks.py`, `backend/app/jobs/generation.py`
- Create: `backend/app/jobs/reservations.py` if no existing scheduler task owns expiry
- Test: `backend/tests/test_generation_recovery.py`

- [ ] Classify temporary versus permanent provider errors.
- [ ] Enforce two retries using the original pinned endpoint/version/settings only.
- [ ] Pause after retry exhaustion or pinned-model unavailability.
- [ ] Add 24-hour expiry and two-hour warning events; release exactly once.
- [ ] Require explicit approval before any replacement model or increased/decreased cost.
- [ ] Test decline, cancellation, expiry, replacement approval, and stale approval.

### Ticket P0-05: Fal-only routing with legacy Modal compatibility

**Dependencies:** P0-02, P0-04.

**Files:**
- Modify: `backend/app/services/providers/registry.py`, `backend/app/services/providers/modal/client.py`, `backend/app/webhooks/modal.py`, `backend/app/jobs/generation.py`, `backend/app/scheduler/tasks.py`
- Test: `backend/tests/test_provider_routing.py`, `backend/tests/test_provider_webhooks.py`

- [ ] Reject Modal for new submissions while allowing historical Modal job lookup/recovery.
- [ ] Ensure no fallback path can choose Modal for a new generation.
- [ ] Preserve legacy provider metadata and callback verification.
- [ ] Test Fal routing, Modal legacy routing, unknown provider rejection, and callback association.

### Ticket P0-06: Reconciliation and transactional background work

**Dependencies:** P0-03, P0-04, P0-05.

**Files:**
- Modify: `backend/app/scheduler/tasks.py`, `backend/app/workers/worker.py`, `backend/app/jobs/queue.py`, `backend/app/models/webhook_event.py`
- Create: `backend/app/services/reconciliation.py` only if existing scheduler code cannot own the interface
- Test: `backend/tests/test_reconciliation.py`, `backend/tests/integration_recovered/test_worker_recovery_recovered.py`

- [ ] Reconcile submitting/generating jobs, missing callbacks, provider terminal status, and cost mismatches.
- [ ] Make reconciliation repeatable and safe after worker crashes.
- [ ] Ensure important state changes enqueue idempotent work after commit.
- [ ] Test repeated reconciliation and callback/worker races.

### Ticket P1-01: Workflow-specific audio and cost controls

**Dependencies:** P0-02, P0-03.

**Files:**
- Modify: `backend/app/services/generation/capabilities.py`, `backend/app/services/generation/pricing.py`, `frontend/src/actions/models.ts`, `frontend/src/components/create/*`, `frontend/src/actions/generation.ts`
- Test: backend compatibility tests and frontend component tests where available

- [ ] Default audio to silence.
- [ ] Validate native audio, narration, music, and silence independently per workflow.
- [ ] Show a live total credit estimate and require confirmation for every increase.
- [ ] Preserve advanced settings across navigation and mobile bottom-sheet use.

### Ticket P1-02: Dashboard resume, Needs attention, and truthful progress

**Dependencies:** P0-01, P0-03, P1-01.

**Files:**
- Modify: `frontend/src/components/home/home-dashboard.tsx`, `frontend/src/components/projects/projects-list.tsx`, `frontend/src/hooks/use-generation-poll.ts`, `frontend/src/hooks/use-project-poll.ts`
- Create: focused notification/progress components under `frontend/src/components/`
- Test: frontend typecheck, lint, and browser checks on 3001

- [ ] Select the newest owned unfinished project by server `updated_at`.
- [ ] Keep failed projects in a separate Needs attention card.
- [ ] Show contextual next actions and real workflow stages/timestamps.
- [ ] Use lightweight thumbnails, not autoplay previews.

### Ticket P1-03: Paused-job decision experience

**Dependencies:** P0-04, P1-02.

**Files:**
- Modify: `frontend/src/components/projects/plan-review.tsx`, `frontend/src/components/projects/project-detail.tsx`, `frontend/src/actions/productions.ts`
- Create: `frontend/src/components/projects/paused-generation-card.tsx`
- Test: frontend interaction/browser checks

- [ ] Show reason, expiry time, alternatives, quality differences, settings, and revised credits.
- [ ] Provide resume, approve replacement, cancel, and wait actions.
- [ ] Never submit a replacement without a fresh server approval token.

### Ticket P1-04: Notification preferences and delivery status

**Dependencies:** P0-04, P1-03.

**Files:**
- Modify: Better Auth/account settings integration and existing notification surfaces
- Create: additive auth/core preference storage only after ownership is confirmed
- Test: notification preference and bounded retry tests

- [ ] Keep in-app notifications authoritative.
- [ ] Make optional email opt-in and granular.
- [ ] Separate mandatory security/recovery/legal/purchase emails from optional updates.
- [ ] Show pending/sent/failed/retrying status without blocking jobs.

### Ticket P1-05: Premium visual system and accessibility gate

**Dependencies:** P1-02, P1-03.

**Files:**
- Modify: `frontend/src/styles/globals.css`, dashboard/workspace components
- Create: lightweight visual primitives only where existing tokens cannot express the requirement
- Test: responsive keyboard/contrast/reduced-motion/performance checks

- [ ] Use selective glass, glossy accents, Lottie, and 3D with lazy loading.
- [ ] Provide static fallbacks and semantic labels.
- [ ] Verify mobile bottom sheets, touch targets, keyboard navigation, contrast, and reduced motion.
- [ ] Avoid adding heavy dependencies without a measured need.

### Ticket P2-01: Quality measurement and catalog operations

**Dependencies:** P0-02, P0-06.

**Files:**
- Modify: provider health/cost models, metrics, admin operations, runbook
- Test: reconciliation and metrics tests

- [ ] Record workflow-specific success, latency, actual cost, and quality feedback.
- [ ] Define reviewed catalog change procedure and audit trail.
- [ ] Add initial operational targets as proposed SLOs, not production claims.

### Ticket P2-02: Production verification and release gates

**Dependencies:** All prior tickets.

- [ ] Verify hosted Fal credentials, callbacks, model access, prices, limits, and reconciliation.
- [ ] Verify Polar sandbox/production decisions, receipts, refunds, and webhook delivery.
- [ ] Verify S3 lifecycle permissions/retention and hosted backup/restore.
- [ ] Verify monitoring ownership, alerts, migrations, rollback, and staging.
- [ ] Run full backend tests, disposable integration tests, frontend lint/typecheck/build, and browser checks.
- [ ] Mark roadmap gates only when evidence exists.

## External blockers

- Hosted Fal credentials, endpoint access, and production callback domain.
- Polar production products, legal entity, currency, tax, refund policy, and reconciliation approval.
- S3 retention/deletion policy and exact cleanup permission or lifecycle rule.
- Notification email provider and alert ownership.
- Hosted database, backup destination, restore target, RPO, and RTO.
- Approved quality-scoring methodology and catalog review owner.

## Rollback principles

- Do not reset databases or rewrite applied migrations.
- Disable new paid generation with the existing kill switch if provider, billing, or reconciliation safety fails.
- Keep historical Modal records and callbacks readable until migration completion is proven.
- Roll back frontend approval UX independently from backend ledger/state changes where possible.
- Restore databases only into isolated copies before any production recovery decision.
