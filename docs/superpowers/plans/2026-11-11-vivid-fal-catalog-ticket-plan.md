# Vivid Gen V2 — Corrected 14-Ticket Plan

Status: **Proposed — specification approved; awaiting ticket-plan review**

This plan is document-only. The design specification has been explicitly approved, but no ticket is authorized for publication or execution until this ticket plan receives separate approval and implementation authorization. MuAPI is deferred and no paid provider call is part of this plan.

## Dependency graph

```text
T01 evidence/security baseline
 ├─> T02 Fal-only boundary and Modal quarantine
 ├─> T03 fake image-to-video safety PoC
  └─> T04 catalog API contract
       └─> T05 quote/pinning/approval
             ├─> T06 retries/replacement/cancellation reconciliation
             ├─> T07 curated catalog and discovery UX
             └─> T08 upload validation and clipping
                    └─> T09 retention/deletion/cleanup
T10 alerts, backup/restore and runbooks (T03,T06,T09)
T11 audio/music presets (T05,T06,T08)
 └─> T12 multi-image (max three)
T13 account/history/result UX hardening (T04,T05; deletion-state display integrates with T09)
T14 browser journey and failure-state verification (T03,T05,T08,T13)
```

T01 is investigative. If it identifies an urgent exploitable security gap, create a separately prioritized security-fix ticket before the affected feature; do not hide remediation in T01.

## Ticket definitions

### T01 — Security, ownership and provider-evidence baseline

**Scope:** inventory actual model/provider paths, ownership checks, upload/storage controls, ledger transitions, callbacks, deletion, rights/pricing evidence and test seams. Reconcile `backend/app/services/generation/service.py`, `backend/app/services/providers/fal/catalog.py`, provider registry, `backend/app/orchestration/executor.py`, `frontend/src/components/projects/plan-review.tsx`, `backend/app/routers/uploads.py`, `backend/app/jobs/cleanup.py`, and integration fixtures.

**Non-goals:** no runtime behavior, schema, provider call, migration, Modal removal, or MuAPI adapter.

**Acceptance:** evidence record per active/historical provider/model; Modal new-work references separated from legacy; direct-upload validation and orphan cleanup gaps documented; urgent security gaps split into separate tickets; no secrets/provider calls. The version-controlled artifact is `docs/superpowers/evidence/fal-model-evidence.yaml`, created by this ticket, with one record per model containing provider, model ID, endpoint/version, capabilities and bounded I/O, official pricing source/date/unit/formula/maximum/additional billable operations, commercial-rights evidence/limitations, evidence status, reviewer/approval status, review date, and rollback/disable rationale. Unsupported fields remain unresolved; no provider evidence or approval is fabricated.

**Verification:** static inspection with `rg --files backend frontend docs`, `git diff --check`, and inspection of the actual scripts/configuration in `backend/pyproject.toml`, `backend/docker-compose.test.yml`, and `frontend/package.json`. No database or provider call is required; the ticket must add a schema/format validation check for the new evidence artifact and document its expected result.

**Rollback/evidence:** documentation-only; attach symbol/path citations and unresolved decisions.

### T02 — Fal-only active-provider boundary and Modal legacy quarantine

**Depends:** T01 and explicit specification approval.

**Scope:** make Fal the only new-job provider; remove Modal-hosted Wan from active catalog, routing, fallback and frontend choices while preserving historical Modal records and minimal reconciliation for old jobs. Do not disable a Fal-hosted Wan model merely by name; evaluate it through the same evidence and cost gates as every other Fal model. Keep MuAPI absent.

**Non-goals:** deleting historical rows, removing callbacks needed for active legacy work, or paid Fal calls.

**Acceptance:** new submissions cannot select Modal-hosted Wan or MuAPI; historical Modal snapshots remain readable; a Fal-hosted Wan model such as `wan-2.5` is not disabled by name alone and may submit only after passing the same evidence gates as other Fal models; no automatic provider switch; startup does not mutate catalog/database.

**Verification:** add `backend/tests/test_provider_boundary.py`, then run `pytest tests/test_provider_boundary.py -q` from `backend`; run `npm run typecheck` from `frontend`. Run `npm run lint` from `frontend` when the existing baseline permits. No live provider.

**Rollback/evidence:** per-provider feature flag/availability rollback; attach route/catalog tests.

### T03 — Deterministic fake image-to-video safety PoC

**Depends:** T01,T02 and approval.

**Scope:** use the existing image-to-video path through FastAPI, ARQ/Redis, PostgreSQL, callbacks, storage and frontend. Extend the fake provider with deterministic success, transient/permanent failure, duplicate/late/stale/invalid callback, missing output, cancellation-like and unknown outcomes.

**Non-goals:** production provider changes, new queue/ledger, paid calls, or broad pipeline rewrite.

**Acceptance:** idempotent reservation/capture/release/refund; pinned request ID and output provenance; owner-scoped private output; bounded retry; unknown outcome holds reservation; rollback is deterministic.

**Verification:** isolated stack only: from the repository root run `docker compose -f backend/docker-compose.test.yml up -d`; from `backend` run `alembic upgrade head` with `DATABASE_URL` targeting `localhost:55432/vividgen_test`; then run `pytest tests/integration -m integration -v` with `TEST_DATABASE_URL` and `REDIS_URL` targeting the test ports. Add and run focused fake-provider tests by path before this ticket is complete. Stop only test containers started for the ticket.

**Rollback/evidence:** fake scenarios behind test configuration; attach test output and state-transition table.

### T04 — Server-owned catalog API vertical slice

**Depends:** T01,T02.

**Scope:** typed backend catalog response for one existing generation form, capability/evidence/eligibility fields, deterministic recommendation, entitlement filtering, and server validation shared by estimate and submission.

**Non-goals:** full catalog expansion, new capabilities, database authority rewrite, or paid calls.

**Acceptance:** frontend has no pricing/model authority; unsupported settings fail identically; incomplete evidence remains visible but paid submission blocks; exact endpoint/version and quote snapshot are pinned.

**Verification:** add `backend/tests/test_catalog_contract.py`, then run `pytest tests/test_catalog_contract.py -q` from `backend`; run `npm run typecheck` from `frontend`. If persistence is added, use the isolated stack and `pytest tests/integration -m integration -v`; otherwise no database is required.

**Rollback/evidence:** per-form availability flag; attach API examples and contract tests.

### T05 — Quote, endpoint pinning and approval contract

**Depends:** T03,T04.

**Scope:** server quote snapshots, maximum approved spend for non-binding estimates, revalidation, every-integer-credit increase approval, immutable approval/audit records and rejection of unbounded/stale pricing. Inspect `backend/app/services/generation/service.py:194,449-465` and `backend/app/orchestration/model_router.py:176+`, where current selection can build a fallback chain; this ticket defines the approval contract that T06 enforces across API and worker paths.

**Non-goals:** provider catalog breadth or UI polish beyond the selected form.

**Acceptance:** no submit without valid bound/max; one-credit increase pauses; stale quote pauses; provider overage becomes reconciliation incident; no silent model/settings/provider change. The originally approved provider, model, endpoint/version, settings, quote, reservation and attempt history are preserved. A different model or provider is never selected automatically; a replacement requires explicit customer approval and a fresh quote, and an unavailable approval fails or pauses safely without submission. The same invariant applies to every API, ARQ worker and webhook path.

**Verification:** add `backend/tests/test_quote_approval.py` (proposed — does not exist yet) covering pinned provider/model/endpoint/settings, no silent substitution, explicit replacement approval, one-credit increases, stale quotes, and fail-safe pause. Run `pytest tests/test_quote_approval.py -q` against the isolated `vividgen_test` stack. Run `npm run typecheck` from `frontend`; run `npm run test:unit` only when the changed frontend behavior is covered there.

**Rollback/evidence:** keep submission disabled if contract cannot prove the bound; attach ledger and approval assertions.

### T06 — Pinned retries and approval-gated replacement/cancellation

**Depends:** T05.

**Scope:** bounded retries on pinned model/settings; pause for replacement approval; explicit cancellation-requested, provider-confirmed, failed, unknown and reconciliation states; 24-hour paused reservation with warning and exactly-once release. Inspect `backend/app/services/generation/service.py:536-693,706-730`, `backend/app/webhooks/fal.py:1-100`, `backend/app/services/providers/modal/webhook.py`, `backend/app/services/providers/base.py`, and the reservation/ledger services. Current `handle_provider_error()` can select another model and current `cancel()` refunds immediately; these are gaps, not verified safety behavior.

**Non-goals:** automatic fallback or provider-side billing assumptions.

**Acceptance:** retries never switch the originally approved provider, model, endpoint/version or settings. A failed/unavailable model never silently triggers another model; replacement requires explicit customer approval and a fresh quote. Every integer-credit increase, including one credit, requires renewed approval; absent approval pauses or fails without submission. Original quote, reservation, attempts, provider job IDs, callback IDs and audit history remain intact. Cancellation distinguishes request from confirmed provider cancellation: timeout, network error, accepted request or missing callback does not prove the provider stopped, so the reservation remains held in reconciliation. Credits release/refund only through the established idempotent settlement path after a confirmed outcome and approved policy. Late/duplicate callbacks cannot double-settle, restore deleted-user access, or recreate inaccessible assets. Unknown outcomes have an explicit reconciliation path and are not converted to confirmed cancellation by an invented timeout.

**Verification:** add `backend/tests/test_retry_cancellation.py` (proposed — does not exist yet) covering pinned retries, no substitution, explicit replacement approval, one-credit increases, approval failure, successful cancellation, uncertain cancellation, provider completion after cancellation request, duplicate/late callbacks, and idempotent settlement. Run `pytest tests/test_retry_cancellation.py -q`; run existing recovery/duplicate suites with `pytest tests/integration_recovered/test_worker_recovery_recovered.py tests/integration_recovered/test_duplicate_callbacks_recovered.py -q` against isolated DB/Redis. Do not use the development database.

**Rollback/evidence:** disable new transitions without refunding unknown outcomes; attach transition matrix.

### T07 — Curated Fal model cards and discovery UX

**Depends:** T04,T05.

**Scope:** reviewed low/medium-cost image/edit/portrait/text-to-video/image-to-video entries, evidence labels, rights-cleared previews/abstract cards, deterministic quality-to-cost/reliability rationale and selective advanced controls.

**Non-goals:** marketplace, unreviewed model import, hidden compatible models, or production enablement without evidence.

**Acceptance:** official evidence for portrait labels; stale/unverified model is discoverable but ineligible; individual rollback; historical snapshots unaffected.

**Verification:** add `backend/tests/test_catalog_evidence.py`, then run `pytest tests/test_catalog_evidence.py -q` from `backend`; from `frontend` run `npm run typecheck` and `npm run lint`. Accessibility assertions belong in the ticket’s concrete component/browser test and must be named before completion; do not claim an unspecified “check”.

**Rollback/evidence:** per-model disable; attach review records and preview provenance.

### T08 — Upload-only, user-selected clipping/shorts

**Depends:** T03,T05,T07.

**Scope:** authenticated user upload, post-upload content/size/duration validation, candidate selection, bounded vertical FFmpeg clips, owned reusable assets, provenance, review/download and idempotent retry.

**Non-goals:** URL/YouTube imports, arbitrary remote fetch, advanced editor or new provider.

**Acceptance:** server enforces ownership/content/limits; malformed/mismatched/oversized uploads are rejected and cleaned; output dimensions/duration are verified; reuse does not create provider generation; failure cleanup is retryable.

**Verification:** run existing media checks from `backend` with `pytest tests/test_media_preflight.py tests/test_fade_schedule.py -q`; add `backend/tests/test_clipping_workflow.py` and run it with `pytest tests/test_clipping_workflow.py -q`; use `pytest tests/integration -m 'integration or ffmpeg' -v` only when the isolated stack and ffmpeg prerequisite are available. Browser coverage is deferred to T14 and uses local services only.

**Rollback/evidence:** disable workflow, retain ownership records; attach media preflight and FFmpeg output evidence.

### T09 — Retention, deletion and storage cleanup

**Depends:** T08 and human retention/legal decision.

**Scope:** configurable policy fields, immediate access revocation, idempotent deletion queue, active-job deletion-pending state, orphan discovery, cleanup retry/metrics, late callback protection and minimal audit preservation.

**Non-goals:** inventing legal retention periods or broadening AWS permissions.

**Acceptance:** no default legal claim; account deletion is replay-safe; denied cleanup is observable and retryable; callbacks cannot restore access or duplicate ledger effects; exact prefix/permission requirement is documented.

**Verification:** run the existing cleanup unit test from `backend` with `pytest tests/test_storage_cleanup.py -q`; add `backend/tests/test_account_deletion.py` and run it with `pytest tests/test_account_deletion.py -q`; use the isolated integration command from T03 when database behavior is involved. No production bucket mutation.

**Rollback/evidence:** pause cleanup worker; attach deletion state and denied-operation tests.

### T10 — Operational alerts, backups/restore and runbooks

**Depends:** T03,T06,T09 and human owners/thresholds.

**Scope:** signal catalog, runbooks, escalation placeholders, backup/restore commands and separate backup-created/restore-verified status.

**Non-goals:** claiming a production restore or enabling alerts without owners/thresholds.

**Acceptance:** every required signal has fields for threshold/window/severity/owner/runbook/escalation/closure; commands match actual Compose/Alembic/S3 setup; no fabricated values enabled.

**Verification:** run `git diff --check` for the runbook-only portion. If executable backup/restore helpers are added, add a named test/script and run it against a disposable local target; otherwise record the exact manual commands as unexecuted. Do not claim a backup or restore was verified without output.

**Rollback/evidence:** disable individual rule; attach runbook command output if exercised.

### T11 — Audio/music presets

**Depends:** T05,T06,T08 and the approved capability sequence; T10 runbooks/alerts are operational follow-up, not a prerequisite unless a specific safety dependency is demonstrated.

**Scope:** audio selection independent of video quality: native audio, narration, music and silence; capability validation and independently priced quote.

**Non-goals:** silent model substitution, unverified providers or multi-image work.

**Acceptance:** silence default unless requested; audio compatibility/cost shown before approval; integer increases require approval; provenance retained.

**Verification:** add `backend/tests/test_audio_presets.py` and run it with `pytest tests/test_audio_presets.py -q` from `backend`; run `npm run typecheck` from `frontend`. No paid calls.

**Rollback/evidence:** disable preset; attach quote and compatibility tests.

### T12 — Multi-image editing, maximum three references

**Depends:** T11.

**Scope:** up to three authenticated, owned references only for explicitly compatible models; validate type/size/count/storage and pricing.

**Non-goals:** arbitrary counts, silent discard, URL imports or new provider.

**Acceptance:** server rejects unsupported/count/ownership violations; all references appear in immutable request snapshot; cost changes require approval.

**Verification:** add `backend/tests/test_multi_image.py` and run it with `pytest tests/test_multi_image.py -q` from `backend`; run `npm run typecheck` and `npm run lint` from `frontend`. Responsive checks must be named in a concrete browser test before completion.

**Rollback/evidence:** per-model disable; attach request snapshot and rejection tests.

### T13 — Account, history and result UX hardening

**Depends:** T04,T05. T09 deletion-state APIs may be integrated when available but do not block unrelated history/result UX; deletion access-revocation requirements remain mandatory for any deletion UI.

**Scope:** searchable generation/project history, credit/purchase ledger views, result/download/retry states, account export/deletion status and clear next actions.

**Non-goals:** changing auth architecture or payment provider.

**Acceptance:** owner-scoped history; no private URL leakage; failed/paused/unknown states explain next action; deletion/export status is truthful and accessible.

**Verification:** from `frontend` run `npm run typecheck`, `npm run lint`, `npm run build`, and `npm run test:unit`; add `backend/tests/test_history_ownership.py` and run it with `pytest tests/test_history_ownership.py -q` from `backend`.

**Rollback/evidence:** page-level flags; attach browser screenshots/test output.

### T14 — Browser journey and failure-state verification

**Depends:** T03,T05,T08,T13.

**Scope:** local browser journey for quote/approval, upload/clipping, truthful progress, failure/retry, paused replacement, download, deletion and reduced-motion/responsive states.

**Non-goals:** live provider or production callback testing.

**Acceptance:** keyboard/contrast/reduced-motion/mobile checks pass; no fabricated progress; no autoplay heavy previews; failures expose actionable recovery without spending.

**Verification:** start only V2 services on ports 8001/3001; from `frontend` run `npm run test:e2e` with the repository Playwright config; run the named backend tests from T03/T05/T08/T13 separately. Record actual output and browser traces.

**Rollback/evidence:** test-only; attach trace/screenshots and command output.

## Common definition of done

Each ticket has focused tests, ownership and billing assertions, safe logs, no secrets/provider URLs, additive verified migrations only when needed, roadmap evidence only after proof, and no production billing enablement. No ticket is ready for publication or execution until the specification is approved.

## Repository evidence and verification matrix

The following distinguishes existing evidence from proposed tests. Commands below were inspected, not executed for this planning pass. Paths marked `proposed — does not exist yet` must be created by the ticket; their tests are not currently passing.

| Ticket | Existing source/tests | Exact verification and prerequisites | Expected result / uncertainty |
|---|---|---|---|
| T01 | Sources: `backend/app/services/providers/fal/catalog.py`, `backend/app/services/providers/registry.py`, `backend/app/services/generation/pricing.py`, `backend/app/routers/uploads.py`, `backend/app/jobs/cleanup.py`. Tests: `backend/tests/test_provider_webhooks.py`, `backend/tests/test_production_config.py`, `backend/tests/test_storage_cleanup.py`. | From `backend`, run `pytest tests/test_provider_webhooks.py tests/test_production_config.py tests/test_storage_cleanup.py -q`; run `git diff --check` from repository root. Proposed — does not exist yet: `backend/tests/test_model_evidence_schema.py`. No DB/provider required. | Inventory and artifact-field validation pass. YAML parsing is **not currently supported by a backend dependency**; no PyYAML/ruamel/jsonschema convention was found. T01 must either add a reviewed dependency or use an explicitly approved dependency-free validation approach; do not claim schema validation now. |
| T02 | Sources: `backend/app/services/providers/registry.py`, `backend/app/services/providers/fal/catalog.py`, `backend/app/orchestration/executor.py`, `frontend/src/components/projects/plan-review.tsx`. Existing webhook coverage: `backend/tests/test_provider_webhooks.py`. | Proposed — does not exist yet: `backend/tests/test_provider_boundary.py`; run `pytest tests/test_provider_boundary.py -q` from `backend`, then `npm run typecheck` and `npm run lint` from `frontend`. No live provider. | Modal-hosted Wan is unavailable for new work; Fal-hosted Wan is evaluated by evidence, not name. Historical snapshots remain readable. |
| T03 | Sources: `backend/app/services/generation/service.py`, `backend/app/services/providers/fake/client.py`, `backend/tests/integration_recovered/conftest.py`. Existing integration tests: `test_credit_race_recovered.py`, `test_duplicate_callbacks_recovered.py`, `test_worker_recovery_recovered.py`. | Start only the isolated stack with `docker compose -f backend/docker-compose.test.yml up -d`; from `backend`, run `alembic upgrade head` with `DATABASE_URL` on `localhost:55432/vividgen_test`; run `pytest tests/integration -m integration -v` with `TEST_DATABASE_URL` and `REDIS_URL`. Proposed — does not exist yet: `backend/tests/test_fake_generation_safety.py`; run it with `pytest tests/test_fake_generation_safety.py -q`. | Deterministic success/transient/permanent/duplicate/stale/missing-output/cancellation/unknown scenarios and ledger invariants. `conftest.py` proves environment wiring; no test result was executed here. |
| T04 | Sources: `backend/app/services/providers/fal/catalog.py`, `backend/app/routers/models.py`, `frontend/src/actions/models.ts`, `frontend/src/actions/generation.ts`. | Proposed — does not exist yet: `backend/tests/test_catalog_contract.py`; run `pytest tests/test_catalog_contract.py -q` from `backend`, plus `npm run typecheck` from `frontend`. Use the isolated DB command from T03 only if persistence is added. | One form consumes server catalog; unsupported settings fail consistently; no frontend pricing authority. |
| T05 | Sources: `backend/app/services/generation/pricing.py`, `backend/app/services/generation/service.py`, credit/entitlement services. Existing related tests: `backend/tests/integration_recovered/test_credit_race_recovered.py`, `test_credit_first_entitlements_recovered.py`. | Proposed — does not exist yet: `backend/tests/test_quote_approval.py`; run `pytest tests/test_quote_approval.py -q` against isolated DB/Redis. From `frontend`, run `npm run typecheck` and only relevant `npm run test:unit`. | Quote snapshots, maximum spend, one-credit reapproval and pinning are asserted. Provider pricing remains external/unverified. |
| T06 | Sources: `backend/app/services/generation/service.py`, `backend/app/webhooks/fal.py`, `backend/app/services/providers/modal/webhook.py`. Existing tests: `backend/tests/integration_recovered/test_worker_recovery_recovered.py`, `test_duplicate_callbacks_recovered.py`. | Proposed — does not exist yet: `backend/tests/test_retry_cancellation.py`; run it with `pytest tests/test_retry_cancellation.py -q`, plus the two existing recovery tests against isolated DB/Redis. | Pinned retries, approval-gated replacement, cancellation uncertainty and exactly-once reconciliation. Current code still refunds on cancellation and can select fallback models; this is unverified target work. |
| T07 | Sources: `backend/app/services/providers/fal/catalog.py`, `backend/app/routers/models.py`, frontend model/catalog actions. | Proposed — does not exist yet: `backend/tests/test_catalog_evidence.py`; run `pytest tests/test_catalog_evidence.py -q`, `npm run typecheck`, and `npm run lint`. No accessibility test tooling is configured in `frontend/package.json` or CI; proposed — does not exist yet: a Playwright accessibility assertion in `frontend/e2e/catalog.spec.ts`, or a separately approved accessibility tool. | Evidence labels and per-model rollback are testable; actual Fal pricing/rights remain unresolved. |
| T08 | Sources: `backend/app/routers/uploads.py`, `backend/app/services/storage/s3.py`, `backend/app/services/media/preflight.py`, `backend/app/services/media/ffmpeg.py`. Existing tests: `backend/tests/test_media_preflight.py`, `backend/tests/test_fade_schedule.py`. | Run `pytest tests/test_media_preflight.py tests/test_fade_schedule.py -q` from `backend`. Proposed — does not exist yet: `backend/tests/test_clipping_workflow.py`; run it with `pytest tests/test_clipping_workflow.py -q`. Integration/FFmpeg testing requires the isolated stack and installed FFmpeg. | Ownership, real media validation, bounded output, cleanup and reuse. Direct presigned PUT content validation remains a gap. |
| T09 | Sources: `backend/app/services/storage/s3.py`, `backend/app/jobs/cleanup.py`, account routes. Existing test: `backend/tests/test_storage_cleanup.py`. | Run `pytest tests/test_storage_cleanup.py -q` from `backend`. Proposed — does not exist yet: `backend/tests/test_account_deletion.py`; run it with `pytest tests/test_account_deletion.py -q` and isolated integration tests when DB behavior is added. | Deletion is idempotent and access-revoking; orphan discovery and AWS permission behavior remain unverified. |
| T10 | Sources: `.github/workflows/frontend-quality.yml`, `backend/app/monitoring/`, `backend/app/jobs/cleanup.py`, Docker configuration. | Run `git diff --check` for documentation. No verified backup/restore command or restore test was found in the repository. Proposed — does not exist yet: a runbook plus disposable backup/restore verification script/test. | Backup/restore is blocked until a human-approved procedure is created and exercised safely; no production restore claim. |
| T11 | Sources: `backend/app/services/providers/audio/`, `backend/app/services/audio/`, generation pricing/catalog. | Proposed — does not exist yet: `backend/tests/test_audio_presets.py`; run `pytest tests/test_audio_presets.py -q` from `backend` and `npm run typecheck` from `frontend`. | Audio is independently validated/priced; no paid provider call. |
| T12 | Sources: generation schemas/capability validation, storage ownership services. | Proposed — does not exist yet: `backend/tests/test_multi_image.py`; run `pytest tests/test_multi_image.py -q`, `npm run typecheck`, and `npm run lint`. | Maximum three owned references and compatibility/cost checks; no arbitrary-count support. |
| T13 | Sources: `frontend/src/actions/projects.ts`, `frontend/src/actions/generation.ts`, account/credit/project pages. Existing frontend tests: `npm run test:unit`; existing ownership tests include `backend/tests/test_authorization.py`. | Proposed — does not exist yet: `backend/tests/test_history_ownership.py`; run it with `pytest tests/test_history_ownership.py -q`. From `frontend`, run `npm run test:unit`, `npm run typecheck`, `npm run lint`, and `npm run build`. | History/result/account UI remains owner-scoped; API ownership coverage must be added. |
| T14 | Sources: `frontend/playwright.config.ts`, `frontend/e2e/smoke.spec.ts`, generation/project pages. | From `frontend`, run `npm run test:e2e`. Proposed browser journey: `frontend/e2e/generation-safety.spec.ts` (does not exist yet). Backend paths: `backend/tests/test_fake_generation_safety.py`, `test_quote_approval.py`, `test_clipping_workflow.py`, and `test_history_ownership.py` (all proposed — do not exist yet) must be run individually from `backend`. | Browser evidence for quote, failure, paused replacement, clipping, download, deletion and reduced motion. No hosted provider test. |

The commands above are repository-supported or explicitly proposed future tests. None were executed during this document-only pass.
