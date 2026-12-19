# Vivid-Gen-V2 performance workstream ticket plan

Status: **approved; published as GitHub issues #9–#22 with 37 dependency links, verified against this plan on 2026-11-18. Implementation status lives in GitHub Issues, not in this document.**
Source evidence: [`docs/performance/N_PLUS_ONE_AUDIT.md`](../../performance/N_PLUS_ONE_AUDIT.md)

## Planning boundaries

This plan does not claim that an N+1 defect exists in every listed hotspot, and it
does not claim that all N+1 queries have been eliminated. The audit is the
measured baseline; this plan sequences investigation and narrowly scoped fixes.

Every ticket must:

- capture before/after query-count evidence at at least two representative
  collection sizes (or explain why a path is not collection-sized);
- label observations as **measured**, **derived**, or **hypothesis**;
- separate database, Redis, external-provider, object-storage/FFmpeg, and
  frontend/network latency rather than attributing one layer's time to another;
- inspect `EXPLAIN`/`EXPLAIN ANALYZE` on representative data before proposing an
  index, and record why the index is needed;
- preserve API response shapes, ordering, pagination semantics, authorization,
  tenant/ownership isolation, credit-ledger integrity, editor revision
  semantics, and T03/T05/T06 safety behavior;
- use isolated test data and the deterministic fake provider. No paid provider
  calls, production changes, database resets, or destructive cleanup;
- include functional, authorization/ownership, financial, and concurrency
  regressions relevant to the path;
- report unverified hosted infrastructure separately from local evidence.

The existing audit's optimizations and verification results remain historical
evidence, not an automatic acceptance of these tickets. Candidate files below
are investigation locations, not guaranteed edit locations.

## Dependency graph

```text
T01
├─ T02 ─┐
├─ T03 ─┤
├─ T04 ─┤
├─ T05 ─┤
├─ T06 ─┤
├─ T07 ─┤
├─ T09 ─┤
└─ ...  │
T08  (T01,T05,T07) ───────────────┐
T10A (T01,T02,T03,T06,T07) ───────┤
T10B (T01,T10A) ──────────────────┤
T11A (T01,T04,T05) ────────────────┤
T11B (T01,T04,T05,T11A) ──────────┤
                                  ▼
T12 (T01–T11B, explicitly)
```

T02–T07 and T09 can proceed independently after T01, subject to shared-file
coordination. T08, T10A/B, and T11A/B wait only for the contracts they actually
consume. T12 is the final cross-cutting verification/report; interim reports
may be delivered after any independently completed ticket.

## Tickets

### T01 — Performance baseline and instrumentation foundation

**Blocked by:** None.
**Scope/hotspots:** Establish repeatable query counters, request timing spans,
and a scenario matrix for representative project, generation, asset, editor,
credit, and worker paths. Candidate areas include existing query-counter tests,
request middleware, worker timing hooks, and the audit reproduction commands.

**Acceptance and verification:**

- A versioned baseline records SQL statement counts, Redis round trips, provider
  calls, storage/FFmpeg time, and frontend request counts separately.
- Each benchmark record captures, where applicable: ticket and
  endpoint/job/workflow identifier; fixture size and data shape; repetition
  count and warm/cold state; database statement count/duration; Redis operation
  count/duration; external-provider operation count/duration; object-storage
  and FFmpeg operation counts/durations; frontend request count, payload size,
  and request duration; measured/derived/hypothesis classification; exact
  command or reproducible procedure; working-tree or source revision (clearly
  distinguishing an uncommitted worktree from a commit); variance,
  environmental assumptions, and known limitations. Components not exercised
  are recorded as `not applicable` or `not measured` with a reason.
- Baselines include at least small and larger fixtures and identify dataset,
  warm/cold state, and measurement variance; no invented latency SLO is added.
- A focused test proves the instrumentation itself does not alter response,
  ownership, ledger, or state-transition behavior.
- `pytest` query-count/instrumentation tests and the documented frontend checks
  run against isolated infrastructure; exact commands and results are recorded.

**Candidate files/modules:** `backend/tests/query_counter.py`,
`backend/tests/integration/test_query_counts.py`, performance probe scripts,
request/worker instrumentation, and `docs/performance/N_PLUS_ONE_AUDIT.md`.

**Regressions:** authentication and tenant scoping; ledger reads; concurrent
requests; fake-provider job state.

**Unresolved dependencies and assumptions:** None identified beyond the
availability of isolated local database/Redis fixtures; no real provider call
is required. **Excludes:** application optimization,
indexes, schema changes, paid calls, and production telemetry rollout.

### T02 — Shared repository reads and pagination efficiency

**Blocked by:** T01 — needs the common measurement harness.
**Scope/hotspots:** Investigate shared project/generation/list repository paths,
pagination, ordering, and repeated lookups. Candidate areas include project,
generation, and shared repository/query helpers.

**Acceptance and verification:**

- For each selected list path, statement count and payload work do not grow
  linearly with page size beyond documented collection work; results, cursors or
  offsets, ordering, and total/count semantics remain identical.
- Payload work is recorded using response byte size, selected/serialized field
  counts where practical, relationship-loading counts, and SQL statement/query
  counts, with fixture size and page size recorded.
- Ownership filters are asserted in tests for owner and non-owner fixtures.
- Concurrent page requests do not duplicate ledger or state mutations.
- Before/after measurements identify DB versus Redis/frontend time.

**Candidate files/modules:** `backend/app/repository/projects.py`,
`backend/app/repository/generations.py`, list routers/schemas, and related tests.

**Unresolved dependencies and assumptions:** Query shapes and pagination
contracts must remain available for T10A; any index hypothesis is deferred to
T10B. **Excludes:** adding indexes without T10B evidence; changing public response
shapes; credit writes; provider behavior.

### T03 — Project, shot, character, and product loading

**Blocked by:** T01.
**Scope/hotspots:** Examine project-detail composition and nested shot/character/
product reads, including editor-facing data. Candidate areas include project
routers, project models, detail schemas, and asset/catalog loaders.

**Acceptance and verification:**

- Detail responses preserve fields, ordering, pagination, revision identifiers,
  and signed-URL ownership behavior.
- Query counts are measured at small and larger shot/character counts and any
  remaining per-item work is either removed or explicitly justified.
- Owner, non-owner, and deleted/hidden asset cases are covered.
- Concurrent reads cannot expose another tenant or mutate editor revisions.

**Candidate files/modules:** project routers/repositories, project/shot models,
editor and asset-library services, schemas, and integration tests.

**Unresolved dependencies and assumptions:** Editor and asset-library contracts
must remain stable; larger representative fixtures must be available without
using production data. **Excludes:** changing editor document semantics, storage policy, or schema
migrations without a separately approved need.

### T04 — Production DAG, plans, tasks, and render workflow reads

**Blocked by:** T01.
**Scope/hotspots:** Measure plan approval/materialization, task dependency
reads, render manifest construction, and production progress. Candidate areas
include orchestration DAG/scheduler, production routers, and render-manifest
builders.

**Acceptance and verification:**

- DAG dependencies, task states, render ordering, and retry semantics are
  unchanged for representative plans.
- Worker and API query counts are measured separately; no claimed improvement
  is accepted without a worker-image or equivalent isolated verification.
- Concurrent completion/resume operations remain idempotent and do not enqueue
  duplicate tasks or charge credits.
- Partial plans and failed render tasks retain actionable state.

**Candidate files/modules:** `backend/app/orchestration/`, production routers,
worker jobs, render-manifest services, and orchestration tests.

**Unresolved dependencies and assumptions:** Any implementation change must
target one measured workflow at a time; worker-image verification may be
required and is not assumed available. **Excludes:** redesigning the DAG, changing render contracts, or provider
selection/fallback rules.

### T05 — Generation history, callbacks, retries, and reconciliation reads

**Blocked by:** T01.
**Scope/hotspots:** Inspect generation list/detail, callback lookup paths, retry
metadata, and reconciliation queries. Candidate areas include generation
repositories/service, Fal webhook handling, and recovery tests.

**Acceptance and verification:**

- Callback and retry query counts are measured without changing idempotency or
  terminal-state guards.
- Approved provider/model/endpoint/settings remain pinned; no fallback or
  unapproved credit increase is introduced (T05/T06 safety preserved).
- Duplicate, late, unknown, and owner-deleted callbacks remain safe and
  auditable; ledger settlement is exactly once.
- History pagination and immutable quote/provider snapshots remain unchanged.

**Candidate files/modules:** generation service/repository, `backend/app/webhooks/`,
provider adapters, worker recovery jobs, and recovered integration tests.

**Unresolved dependencies and assumptions:** Callback and reconciliation
behavior must remain compatible with the existing T05/T06 safety contract;
hosted provider behavior is not locally verified. **Excludes:** new providers, paid calls, or changing cancellation/refund policy.

### T06 — Credits, entitlements, and dashboard aggregates

**Blocked by:** T01.
**Scope/hotspots:** Measure usage, entitlement, credit-history, and dashboard
aggregate reads, including repeated transaction scans. Candidate areas include
entitlement services, account/credits routers, and frontend usage actions.

**Acceptance and verification:**

- Credit balances, reservations, captures, releases, refunds, and immutable
  ledger history are byte-for-byte semantically preserved.
- Aggregates use bounded/projection queries where evidence supports it; no
  unapproved charge or refund is possible under concurrent requests.
- Owner isolation and account deletion/retention behavior are tested.
- DB, Redis, and frontend request costs are reported separately.

**Candidate files/modules:** entitlements/ledger services, account and usage
routers, credit schemas/actions, and concurrency tests.

**Unresolved dependencies and assumptions:** Retention, deletion, and alert
policies remain external decisions where not already documented. **Excludes:** pricing-policy changes, payment provider changes, or new billing
features.

### T07 — Asset library, editor timeline, captions, and media metadata

**Blocked by:** T01.
**Scope/hotspots:** Investigate asset catalog/list/detail, timeline revisions,
caption/media metadata, presigning, and thumbnail/manifest access. Candidate
areas include asset-library/editor services, storage helpers, and frontend
library/editor data loaders.

**Acceptance and verification:**

- Asset ownership, private URLs, retention/deletion, provenance, and immutable
  editor revisions are preserved.
- Query and presign counts are measured across representative asset/timeline
  sizes; storage and FFmpeg time are not mislabeled as DB time.
- Concurrent revision saves and asset reuse remain conflict-safe and idempotent.
- Download/result response shapes remain compatible.

**Candidate files/modules:** `backend/app/services/asset_library/`, editor and
storage services, media metadata code, asset routers, and frontend editor/library.

**Unresolved dependencies and assumptions:** Private storage behavior is tested
with doubles/local fixtures; hosted IAM and lifecycle behavior remain unverified.
**Excludes:** broad IAM/CORS changes, public objects, or new media formats.

### T08 — Deferred storage and external-operation scheduling

**Blocked by:** T01, T05, T07 — needs baseline, callback/reconciliation
semantics, and asset ownership/provenance contracts.
**Scope/hotspots:** Deliver one bounded first slice around a measured storage
lifecycle/cleanup path that currently runs inline or per item. Export, duration
probing, presigning, and unrelated media processing are follow-up work unless
evidence proves they are inseparable. Candidate areas include the selected
cleanup job, storage adapter, and the smallest required queue helper.

**Acceptance and verification:**

- When exercised, database work, storage/network operations, and FFmpeg/media
  processing have separate duration and operation measurements; retries and
  failed cleanup attempts are recorded separately.
- Moving work to a job (if justified) preserves ownership, cancellation,
  retries, cleanup, signed URL expiry, and output/source separation.
- Failed/abandoned cleanup is idempotent and does not delete another owner’s
  object; uncertain provider outcomes do not release credits prematurely.
- Tests use fake provider and isolated object/storage doubles; no live S3 or
  paid provider action.

**Candidate files/modules:** cleanup/export jobs, media services, S3 adapter,
ARQ queue helpers, and storage lifecycle tests.

**Unresolved dependencies and assumptions:** The exact cleanup path and
retention/deletion policy must be identified from existing behavior; no hosted
IAM or lifecycle capability is assumed. **Excludes:** export, duration probing,
presigning, unrelated media processing, IAM policy widening, bucket changes, or
unapproved retention policy.

### T09 — Frontend request duplication and polling control

**Blocked by:** T01.
**Scope/hotspots:** Measure client request frequency, duplicate refreshes,
hidden-tab behavior, polling loops, and request payload size. Candidate areas
include project/generation polling hooks, dashboard/library actions, and server
actions.

**Acceptance and verification:**

- Before/after browser traces show request counts and payload sizes for visible,
  hidden, error, and reconnect states; no invented latency target is used.
- Local/test browser journeys record request count, duplicate request count,
  request duration, payload transfer size, polling interval/backoff, and the
  point at which polling ceases after a terminal state. These traces do not
  represent production performance.
- Polling remains truthful, ownership-protected, cancellation-aware, and
  reduced-motion/accessibility compatible.
- No duplicate mutation, credit action, editor save, or route refresh is caused
  by the optimization.
- Existing response shapes and pagination remain consumable.

**Candidate files/modules:** frontend polling hooks, actions, pages/components,
and browser/unit tests.

**Unresolved dependencies and assumptions:** Browser instrumentation must run
against local/test journeys only; production network conditions are unknown.
**Excludes:** replacing polling with a new realtime subsystem, backend schema
changes, or speculative UI redesign.

### T10A — Search, filtering, pagination, and payload shaping

**Blocked by:** T01, T02, T03, T06, T07 — query shapes and public contracts
must be understood before shaping list/search responses.
**Scope/hotspots:** Review project, generation, asset, credit-history, and other
search/filter endpoints for duplicate work, unbounded payloads, and pagination
behavior.

**Acceptance and verification:**

- Search/filter/pagination results, ordering, empty states, counts, cursors,
  and API response schemas remain compatible or are versioned explicitly.
- Payload-size and statement-count before/after evidence is recorded at
  representative filter selectivity and page sizes.
- Authorization/ownership and ledger/history visibility are covered, including
  concurrent page requests.
- Frontend consumers and browser flows pass without client-side re-fetch loops.

**Candidate files/modules:** list/search routers, repositories, schemas, frontend
libraries/actions, and API/browser tests.

**Unresolved dependencies and assumptions:** Final API consumers and search
selectivity fixtures must be identified before shaping payloads. **Excludes:** index creation and query-plan claims; those belong to T10B.

### T10B — Evidence-based indexes and query plans

**Blocked by:** T01, T10A — index work must follow measured query shapes and
payload contracts.
**Scope/hotspots:** Inspect `EXPLAIN`/`EXPLAIN ANALYZE`, selectivity, sort/filter
patterns, and existing migration/index state for queries proven expensive by
T01/T10A.

**Acceptance and verification:**

- Every proposed index has a captured plan comparison, workload assumptions,
  write/storage cost discussion, and a reason an existing index is insufficient.
- No index is added for a hypothesis alone; if no evidence supports one, record
  that conclusion.
- Migrations, if genuinely required, are additive, reversible where practical,
  and tested against an isolated database without reset or data loss.
- Ownership predicates, ledger constraints, pagination ordering, and concurrent
  writes remain correct.

**Candidate files/modules:** Alembic migration candidates, repository queries,
query-plan scripts/tests, and performance documentation.

**Unresolved dependencies and assumptions:** An isolated database with
representative data and query-plan access is required; hosted plans remain
unknown. **Excludes:** blanket indexing, hosted migration, or schema rewrites to chase a
latency number.

### T11A — Queue and scheduler efficiency

**Blocked by:** T01, T04, T05 — queue changes depend on task semantics and
recovery/callback behavior. T08 is not a blocker unless this ticket explicitly
changes scheduling for T08's storage/media jobs; that dependency must then be
named and justified in the implementation report.
**Scope/hotspots:** Measure enqueue/dequeue, scheduler scans, batching, retry
backoff, and stale-task discovery. Candidate areas include ARQ jobs, scheduler
tasks, queue helpers, and stuck-job reconciliation.

**Acceptance and verification:**

- Queue/scheduler DB and Redis operations and scan bounds are measured
  before/after. Duplicate enqueue rate is reported as (duplicate enqueue
  attempts) / (all enqueue attempts), with the scheduler/enqueue events counted
  named explicitly; duplicate attempts are distinguished from successfully
  duplicated jobs. Deterministic fake jobs and idempotency assertions are used.
- Valid task ordering, retry limits, provider pinning, callback idempotency, and
  credit reservations remain unchanged.
- Concurrent scheduler instances do not duplicate work or skip eligible tasks.
- Worker interruption and restart tests demonstrate safe recovery with fake
  provider jobs.

**Candidate files/modules:** `backend/app/jobs/`, `backend/app/scheduler/`,
queue/recovery helpers, and isolated worker tests.

**Unresolved dependencies and assumptions:** Scheduler event definitions and
fake-job fixtures must be stable enough to identify the numerator and
denominator; no production queue volume is assumed. **Excludes:** worker lease semantics; those are T11B.

### T11B — Worker concurrency, leases, and recovery safety

**Blocked by:** T01, T04, T05, T11A — lease/concurrency changes require stable
queue scheduling and generation/DAG recovery semantics.
**Scope/hotspots:** Inspect worker claims, leases, heartbeats, cancellation,
crash recovery, and concurrent completion paths.

**Acceptance and verification:**

- A task is owned by at most one active worker lease; expired leases recover
  without duplicate provider submission or credit settlement.
- Crash, timeout, late callback, duplicate callback, and cancellation-requested
  scenarios preserve pinned settings, reservations, audit history, and private
  outputs.
- Financial, ownership, and terminal-state invariants are asserted under
  concurrency against isolated DB/Redis and the fake provider.
- Recovery evidence distinguishes DB/Redis/provider/storage time.

**Candidate files/modules:** worker implementation, generation/production jobs,
lease/recovery helpers, Fal callbacks, and recovered integration tests.

**Unresolved dependencies and assumptions:** Lease duration, heartbeat, and
recovery policy must follow existing contracts; unsupported provider cancellation
behavior remains an operational blocker. **Excludes:** automatic provider/model fallback, new provider integration, or
  changing the approved cancellation/refund policy.

### T12 — Cross-cutting verification and reporting

**Blocked by:** T01, T02, T03, T04, T05, T06, T07, T08, T09, T10A, T10B,
T11A, T11B.
**Scope/hotspots:** Re-run the agreed scenario matrix across backend, workers,
frontend, storage doubles, and fake-provider journeys; reconcile findings with
the audit and roadmap.

**Acceptance and verification:**

- A final evidence report contains commands, fixture sizes, query counts,
  latency-component breakdowns, plans, variance, and measured/derived/
  hypothesis labels for every claimed result.
- Functional, auth/ownership, ledger, editor-revision, concurrency, retry,
  callback, cancellation, cleanup, and pagination regressions pass or are
  explicitly documented as blockers.
- No report claims production readiness, all-N+1 elimination, hosted storage,
  provider, billing, alert, or backup verification without evidence.
- The roadmap is updated only for verified outcomes; interim ticket reports are
  retained and linked.

**Candidate files/modules:** `docs/performance/`, roadmap, aggregate test
reports, browser checks, and CI/performance scripts.

**Unresolved dependencies and assumptions:** Hosted provider, storage, billing,
alert, backup, retention, and legal evidence remains external unless explicitly
verified; interim reports must remain traceable. **Excludes:** production deployment, paid calls, hosted migrations, and policy
decisions not yet approved.

## Review questions before publication

1. Is the 14-node form (T01–T09, T10A, T10B, T11A, T11B, T12) the desired
   granularity, or should any slice be merged/split?
2. Are the blocking edges minimal and technically justified?
3. Should this companion plan replace a performance plan that exists outside the
   repository, or should it remain alongside the audit as drafted here?
4. Which unresolved retention, alert ownership/threshold, commercial-rights, or
   paid-benchmark decisions must be approved before any ticket can enable a
   production action?

No GitHub issues were created by this planning pass: all 14 canonical tickets already existed as open issues #9–#22 and were verified against this plan instead of being duplicated. Their 37 GitHub-native `blocked_by` links match the dependency graph above and were re-verified on 2026-11-18.
