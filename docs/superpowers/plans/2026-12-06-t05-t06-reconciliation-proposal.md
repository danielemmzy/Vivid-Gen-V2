# T05/T06 reconciliation and cancellation-expiry proposal

Status: **proposal only — nothing here is implemented.** Written 2026-12-06 against
HEAD `f3054c75c58bfb4faffa800772f7057fcfe99d60` (branch
`codex/performance-integration-clean`) and the T05/T06 work in the worktree.

Scope: the two unsettled states T05/T06 can create, plus the concurrency rules
any expiry/settlement action must obey. The scheduler query-count regression
(`tests/integration/test_scheduler_query_counts.py`, 7 vs 6 statements) and the
production-config test failure are deliberately out of scope.

## 1. Current behavior (verified by reading the code)

### 1.1 Unknown submission outcome

`GenerationService._mark_submission_outcome_unknown` (service.py ~line 650) leaves
the row in `processing` with:

- `error_code = "PROVIDER_OUTCOME_UNKNOWN"`
- `metadata.reconciliation = {status: "required", reason:
  "provider_submission_outcome_unknown", detected_at, attempted_model_id,
  credits_held}`
- the submission claim released, and a `GenerationAttempt` row with
  `failure_type="unknown"` as the audit record of the ambiguous call.

Credits stay reserved. `sweep_stuck_generations` (scheduler/tasks.py) finds such a
row only while its status is `processing`, and then logs
`reconciliation_required_unknown_submission` and `continue`s. There is no
resolution path at all today.

**Correlation gap (confirmed defect, not a test artifact).** The provider assigns
the request id server-side: `FalProvider._submit` returns
`handler.request_id` from the submit response (providers/fal/client.py:44-46). If
the submit raised after the provider accepted it, we never learn that id. A later
completion webhook therefore arrives with a `request_id` that
`get_by_provider_request_id_for_update` cannot match, and `handle_fal_webhook`
returns `{"ok": True, "ignored": True}` after marking the `WebhookEvent` processed.
The provider status API is also keyed by request id, so it cannot be polled
either. Consequences:

- The sweep cannot resolve these rows from provider evidence.
- A late webhook is preserved in `core.webhook_event` for audit but is not linked
  to the generation.
- `FalProvider._submit` additionally retries transient exceptions twice
  (`_TRANSIENT_RETRIES = 2`), so one ambiguous timeout can already have produced
  up to three provider submissions. Any automatic retry or refund policy has to
  account for that, which is another reason not to automate settlement blindly.

### 1.2 Cancellation request that never reaches a worker

`GenerationService.cancel` (service.py ~line 849) only records:
status `cancellation_requested`, `metadata.cancellation = {status: "requested",
source, requested_at, provider_contacted, provider_request_id, credits_held}`.
Nothing is refunded. Settlement happens in exactly three places:

1. `submit_queued` → `_settle_unsubmitted_cancellation` when a worker runs and the
   row has no `provider_request_id`.
2. `confirm_provider_cancellation` on a provider `CANCELLED` webhook.
3. The completion webhook (status → `postprocessing`, cancellation marked
   `superseded_by_completion`, normal charge path settles).

**Gap: the sweep never sees this state.** `GenerationRepository.list_stuck`
(repository/generations.py:76) filters
`status IN ('queued','processing','postprocessing')`, so
`cancellation_requested` is invisible to the reconciliation sweep. If the ARQ job
is lost (Redis data loss, worker crash before pickup, enqueue failure after the
`cancel` commit), the row holds its credits indefinitely **and**
`count_active_for_user` counts the status, so the user's concurrency slot is
consumed permanently. Only an operator can currently recover it.

**Secondary race (confirmed by inspection).** `submit_queued` commits the
submission claim, calls the provider, then re-locks the row and does:

```python
if not row or row.status != GenerationStatus.QUEUED:
    return
```

If the user requests cancellation inside that window, the successful submission is
discarded and `provider_request_id` is never persisted. The `GenerationAttempt`
row with `SUCCEEDED` **is** written before that check, so evidence survives. But
`provider_request_id IS NULL` is then no longer proof the provider never ran, and
a naive expiry that keys on it would refund a job that is actually running. This
must be fixed before any automated expiry exists.

## 2. Proposed behavior

### 2.1 Fix the mid-flight submission race (prerequisite, smallest change)

In `submit_queued`, replace the "status must still be `queued`" bail-out with:

- If the row is `cancellation_requested` and a submission succeeded: persist
  `provider_request_id`, `started_at`, `model_id`, `retry_count`,
  `attempted_model_ids`, release the claim, keep status `cancellation_requested`,
  and set `cancellation.provider_contacted = True` with `cancellation.status`
  left `requested`. The provider outcome then settles it through the existing
  webhook paths.
- Do not call the provider's cancel API from the worker in this slice. Doing so
  needs its own exactly-once guarantee and provider client method.

Then harden `_settle_unsubmitted_cancellation` to require all of:

- `provider_request_id IS NULL`
- no `GenerationAttempt` with `status = SUCCEEDED` for the generation
- no active submission claim (`claim_is_active` false)

and to re-check those under `get_for_update` inside its own transaction.

### 2.2 Reconciling unknown submissions (needs a product decision)

There is no automatic signal to key on, so the honest options are:

- **A. Operator resolution (recommended first step).** Leave the row held, but
  make it actionable: an idempotent internal entry point that takes
  `generation_id` + an explicit resolution — `provider_charged`,
  `provider_cancelled`, or `no_submission_found` — plus a free-text reference to
  the provider dashboard/billing record. Effects: `no_submission_found` /
  `provider_cancelled` refund through `CreditService.refund` and move to
  `refunded`/`cancelled`; `provider_charged` settles as a normal charge. All three
  set `reconciliation.status = "resolved"`, `resolution`, `resolved_by`,
  `resolved_at`, `resolved_reference`, and keep the original `detected_at`
  fields.
- **B. Quarantine timeout.** After a configurable window, auto-refund rows with no
  provider evidence. This is a money-moving policy and must not be introduced
  silently: it needs an approved default, a named setting, and the explicit
  acknowledgement that a slow-but-accepted submission would then be refunded
  while the provider still bills us.
- **C. Correlation id.** True automation requires a client-generated id the
  provider echoes back, which fal does not expose today. Out of scope until the
  provider/API supports it.

Recommendation: implement **A** now (it is idempotent, auditable, and moves no
money automatically), keep current sweep behavior for these rows, and treat the
quarantine window as an explicit product decision.

### 2.3 Cancellation requests with no worker (needs an approved expiry policy)

Prerequisite: section 2.1. Then:

1. Add `cancellation_requested` to `list_stuck`'s status filter (no test pins the
   exact tuple; `tests/test_scheduler_scan_bounds.py` only asserts a filter
   exists, a limit, and the `created_at <` bound, so it stays green).
2. In the sweep, handle the status explicitly:
   - `provider_request_id` present → leave it alone; only the provider (webhook)
     may settle it. Log `reconciliation_cancellation_awaiting_provider`.
   - otherwise, when the row is older than the approved expiry **and** the
     section 2.1 evidence checks pass → call the same
     `_settle_unsubmitted_cancellation` path, tagging
     `cancellation.settled_by = "reconciliation_sweep"`.
3. Expiry value: **not chosen here.** It must be ≥ `job_timeout` + submission
   margin so no worker can still be in flight, must live in settings, and must
   default to disabled/unset until approved. No 24-hour constant is introduced by
   this proposal.

## 3. Idempotency and concurrency rules (both items)

- Every settlement runs under `GenerationRepository.get_for_update` and re-checks
  the state it depends on *inside* the transaction that mutates it, following the
  existing `confirm_provider_cancellation` pattern.
- Refunds stay on `CreditService.refund`: balance row lock first, ledger
  pre-check, then the partial unique index on
  `credit_transaction.external_reference` (migration 0012) as the final guard.
  A concurrent loser does not touch the balance.
- Marker transitions are one-way: `required → resolved`. A resolved marker is
  never re-opened; resolution of an already-resolved or terminal row is a no-op
  that returns the current state.
- Sweep re-enqueueing keeps using ARQ `_job_id`-based de-duplication already used
  by `enqueue_preview_render`/`enqueue_planning_job`, so two sweeps cannot create
  two settlement jobs for one row.
- Never settle while a submission claim is active, and never settle a row with a
  `SUCCEEDED` attempt on record.

## 4. Audit trail

- Unknown-outcome rows keep the existing `error_code`, marker fields, and the
  `failure_type="unknown"` attempt row; resolution appends `resolution`,
  `resolved_by`, `resolved_at`, `resolved_reference` without erasing detection
  data.
- Cancellation settlement keeps `cancellation.requested_at`,
  `provider_contacted`, and adds `settled_at`, `settled_by`, `refunded_credits`
  (the existing `_settle_unsubmitted_cancellation` shape) plus a
  `generation_cancellation_settled_unsubmitted` log line.
- Every refund/settlement already leaves a `core.credit_transaction` row; no new
  ledger table or money-moving transition is proposed.

## 5. Regression tests to add with the implementation

1. Sweep settles an aged `cancellation_requested` row with no provider id exactly
   once; a second sweep pass is a no-op and the ledger has one refund.
2. Sweep does **not** settle a `cancellation_requested` row that has a
   `SUCCEEDED` attempt, an active claim, or a `provider_request_id`.
3. `submit_queued` records `provider_request_id` when cancellation was requested
   mid-flight and leaves the row non-terminal (the section 2.1 race).
4. A completion webhook after that mid-flight cancel is authoritative
   (postprocessing, no refund), matching the existing acceptance test.
5. Unknown-submission resolution is idempotent, refuses terminal rows and rows
   with a `provider_request_id`, and refunds at most once under concurrent calls.
6. A user whose cancellation is settled by the sweep can immediately start a new
   generation (`count_active_for_user` drops the row).
