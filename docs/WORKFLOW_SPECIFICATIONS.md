# Vivid Gen V2 launch workflow specifications

**Status:** Product-owner decisions recorded; API contracts marked verified only where the audits/source establish them.  
**Planning only:** No code, migrations, services, tests, database, or external provider were changed or run.

## WF-01 — Quote and confirm a standalone generation

### User goal and scope

Choose a supported output and understand the requested work and maximum credit charge before Vivid submits paid work. Includes text/image/video generation; modality-specific fields differ. `/create/text-to-video` currently creates a project and storyboard plan, not a standalone clip, per the repeat-submit addendum.

### Preconditions and permissions

- Authenticated, verified, owner-scoped user; generation feature enabled; model is enabled and supports requested type/settings.
- Backend produces quote from model, settings, duration/count, and applicable cost source. Approximate costs must be labeled.
- Balance/free allowance and user concurrency/storage rules checked server-side.

### Happy path

1. User selects prompt/input, model, duration, resolution, audio and output count where supported.
2. UI requests/receives a quote and renders a plain summary: output, model/quality, duration/count, estimate accuracy label, total credits, and free vs paid balance effects.
3. User confirms. Store an immutable request/quote snapshot and a unique idempotency key for this intentional action.
4. Backend validates ownership and request, checks approval/quote version and available balance, reserves credits atomically, then enqueues/submits once.
5. UI shows queued/processing state using actual API status; on completion show output and credits charged/refunded. Do not invent percent/ETA/hardware telemetry absent in response.

### Quote change / alternatives

- If model rate, settings, duration, or available cost evidence changes before submission, backend returns a new quote and human-readable reason. Do not enqueue until the new quote is confirmed.
- Offer a cheaper supported model/setting only as a separate option with its own quote and capability summary. Never silently substitute.
- Confirmed quote is the maximum user charge for that action. If later measured cost is higher, record the variance as Vivid cost; never charge extra without a new user-confirmed action.
- Unknown precise-cost model can be shown with an approximate label/warning under PD-10, but remains subject to an approved quote cap. Exact exposure guard is unresolved.

### Existing endpoint evidence / unknown contracts

- Verified by audit: FastAPI generation router has `POST /api/v1/generations/...` routes and accepts optional `Idempotency-Key`; `GenerationService.create` checks keyed dedupe and handles a unique-key race. The audit says regular frontend actions currently omit the header.
- Exact endpoint per modality, request fields, response schema, quote/preflight endpoint, quote-version field and changed-payload conflict contract must be taken from current source during implementation; do not invent a new endpoint in Stitch.
- Idempotency semantics are approved: same key/same payload returns same generation/reservation; same key/changed payload conflicts; a new intentional action uses a new key.

### Failure, retry, cancellation and recovery

- Provider-confirmed transient error: one automatic retry on the same approved provider/model/settings. If the second attempt fails, fail and refund the reservation once.
- Permanent error: stop and refund according to actual provider cost; offer a new intentional attempt with a fresh quote/key.
- Submission outcome unknown (timeout/protocol ambiguity): hold credits, reconcile, no automatic retry/refund. If inconclusive, remain unresolved for manual review. Surface uncertainty clearly.
- Cancellation before retry submission prevents retry. After provider submission, request provider cancellation only when still cancellable. “Cancellation requested” is not “cancelled.” If too late/billable, tell user and do not promise refund. If confirmed cancelled with zero billable provider cost, full refund. Partial cost rule requires verified provider behavior.
- Duplicate/out-of-order callbacks must not charge/refund twice. Static source reports guards; runtime verification is outstanding.

### Security, acceptance and verification

- Never trust browser-supplied cost, ownership, provider request IDs, or S3 keys. Keep secrets, prompts, and signed URLs out of logs.
- Accept only owned inputs and authorized models; reserve/capture/refund through existing core ledger ownership.
- Tests required: same-key same/different payload, concurrent duplicate submissions, fresh-intent key, response-lost retry, changed quote no provider call before consent, one automatic retry only, unknown outcome hold/manual path, duplicate callbacks, cancellation/complete race, under-reservation cap.
- Tests not run for this planning phase.

## WF-02 — Free trial, one-time credit packs and balance spending

### Approved experience

- New account gets one bounded free allowance for one selected low-cost video and one AI Director plan. Trial expires after 30 days; free balance is spent before purchased balance.
- Three one-time credit pack sizes are planned; amount/prices and currency are not set until cost evidence and legal review. Purchased credits do not expire subject to legal review.
- If provider grant/approved free-generation budget is empty, stop new free video generations. Keep basic editing and existing project access available.
- Verify the provider grant actually covers the selected provider/model and usage or require an approved Vivid spend budget before enabling free generation. Do not infer production coverage from an advertised free tier.
- Measure provider calls, retries and processing overhead before setting the starter-credit amount; it should cover one specifically allowlisted low-cost video. Enforce a fixed model/settings allowlist on the backend and reject modified requests outside it.
- Require verified email, one starter grant per account, and abuse rate limits/monitoring. Treat verification as a control, not proof of one person per account.
- Consume a free Director entitlement only after a valid plan is delivered and saved. A delivered plan consumes it even if discarded; editing is free, but a new planning run requires a quote. Failures do not consume it and retries reuse the same plan intent.
- One confirmed transient video retry remains part of the same free generation action and must be included in grant-cost measurement.
- Enforce per-action and combined per-account daily provider-cost exposure across generation and Director. Use Vivid's configured operations timezone, reserve a conservative upper cost bound, and block new provider submissions when a limit is reached or cost cannot be bounded. Preserve existing work, editing and downloads; show the next eligible try time without exposing internal budget figures.
- Set the three one-time pack sizes/prices after measuring material costs and sustainable margin. Select one explicit launch currency only after payment/legal review; do not imply numeric pack pricing is ready before those gates.

### Existing evidence and unknowns

- V2 has credit ledger/reservation/refund and Polar order grant paths in source; audited Polar product IDs/prices are not configured in example settings. Exact checkout and frontend response contract must be verified before implementation.
- Existing credit value is a display/accounting conversion, not by itself a final product price. Do not copy Stitch's illustrative dollar/credit amounts.
- Needed contracts: starter grant idempotency and source/expiry; order-paid grant exact-once; free-first ledger consumption; quote endpoint/balance; pack list; checkout return/callback; grant exhaustion behavior; user usage history.

### Safeguards / acceptance

- Grant exactly once per eligible account; enforce eligibility, duration and spend caps on the backend.
- Pack purchase grants credits exactly once per verified external order; no credit on unverified browser redirect.
- Ledger distinguishes free vs purchased lots, expiry, reservation, charge, release/refund and purchase reference.
- Handle insufficient balance before provider enqueue with clear amount needed and pack choices.
- Verify duplicate order callback, grant expiry, free-first consumption, refund preserving source lots, failed checkout, concurrent balance reservation and grant exhaustion.

## WF-03 — AI Director planning and multi-scene production

### User goal and flow

1. User creates/opens project, enters a brief, and requests the free one-time Director plan or pays the displayed plan quote after the free allowance is used.
2. Director produces a plan; user reviews/edits scenes.
3. Before production start, show total and per-scene estimate, key settings, and credit reservation. User approves.
4. Backend validates project ownership and approved plan, reserves budget/credits consistently, and starts dependency-aware scene work.
5. If remaining quote changes before a later paid scene, pause before the next scene and request new approval. Do not exceed approved user cap.
6. User can see honest queued/running/failed/completed state and resume/retry according to scene outcome.

### Source-level contracts and risks

- Planning-job route is reported as `POST /projects/{id}/plan-jobs` with active-job reuse and a unique active-project index; exact response schema must be verified in implementation.
- Production start routes `/projects/{id}/generate` and `/productions/{id}/start` exist per addendum; task enqueue has state/row guards, but production budget reserve was identified as potentially duplicate under concurrent starts. Test and fix ledger invariant before paid release.
- Worker scene idempotency derives stable key from task ID and attempt start time; reported implemented but not runtime-verified.
- User-facing manual shot submit/regenerate lack the same server idempotency/locking evidence and are high priority.
- One free Director plan is per account across projects; consume it safely under replay and concurrent requests. Measure provider/model/token costs before defining paid plan quotes.
- Repeated project creation after a lost response must return the same project and plan job. The idempotency boundary must cover the create + plan sequence; existing active plan-job dedupe after project creation is not enough.
- Keep each idempotency key or a safe tombstone/fingerprint for the associated record's retention period. Bind it to authenticated user and operation; same key plus changed canonical payload conflicts; concurrent same-key submissions return one result.
- Concurrent start calls for one production must yield one active run and one budget reserve ledger effect. This is a required invariant, not verified behavior.
- Repeated shot submit/regenerate while the shot is active returns the existing job without reserving credits again. After it finishes, a deliberate regeneration uses a new quote and key.

### Acceptance

- One free Director entitlement cannot be consumed twice by replay/concurrency; paid plan cost is shown and confirmed before provider call.
- Production summary shows total + per-scene estimate and quote provenance; approval snapshot is immutable.
- Concurrent start creates one consistent reservation and one active run; no duplicate budget-ledger reserve.
- Changed remaining quote pauses before next paid scene; continue requires approval; cancel/pause path preserves completed work.
- Tests: ownership, planning-job dedupe, free-plan entitlement race, budget reservation concurrency, scene retry/resume/idempotency, quote change, worker crash/recovery, callback duplicates.

## WF-04 — Projects, archive and storage quota

- Free users may have one active project; archiving releases that active-project slot but does not delete data or stop storage accounting.
- Show storage usage and limit before upload; at limit reject new uploads with clear options (delete user-selected content, download, or upgrade/obtain additional capacity if offered). Never delete automatically.
- Use one account-wide quota including archived project files; show usage sources and do not delete archived work automatically. Set numeric quota after storage/egress cost measurement.
- Warn at 80%, 95% and 100% of quota. Use recoverable trash for user-deleted files; trash continues to count against quota until permanent deletion, with the rule explained to users. Account deletion follows a documented media-deletion process and retains only legally required minimum financial/deduplication evidence.
- Count persistent uploads, generated scenes and exports. Track temporary uploads separately. Validate actual uploaded size before project attachment; if quota would be exceeded, explain how to free space and let the user retry.
- Reserve declared upload bytes before issuing a presigned URL, then reconcile against the actual object size before attachment. Release reservations only on confirmed failure or expiry; persist and inspect the actual file before treating it as a usable asset.
- Count every persistent Vivid-managed file, including stored derivatives, and show category-level usage. Reject attachment that exceeds remaining quota; never move or delete another file to make room.
- Keep user-deleted files in recoverable trash for 30 days. Restoring requires available quota; “Empty trash” requires explicit irreversible-action confirmation. Keep trash counted until verified permanent deletion.
- Send one in-app warning per upward crossing of 80%, 95% and 100%; reset each threshold only below it. Use durable warning records and bounded email retry with delivery status; email failures never block storage actions.
- On confirmed account-deletion consent, promptly enqueue media cleanup, show pending status and queued/retained categories, and report completion only after verified deletion. Retain only legally required financial/deduplication evidence.
- At quota, block new storage-creating work but preserve editing, downloads and existing asset access. Unarchive requires an available active-project slot; the user archives/deletes another project first. Keep archived projects until explicit user deletion, subject to legal requirements.
- Uploads must retain existing private S3 presign, ownership-prefix validation, content allowlist/size checks and short-lived URL patterns. Exact current route contract should be read from `backend/app/routers/uploads.py` and related actions during implementation.
- Archive/unarchive route and semantics were not found in parent audit; proposed capability, not verified existing API. A project list filter/state will be needed if archive is implemented.
- Project-create replay protection is approved: same intent/request key returns the existing project and planning job. A genuinely new project action uses a new key. Exact API key transport/storage and response contract must be verified or proposed explicitly.
- Tests: archive only changes active quota; stored bytes remain counted; upload race at quota; cross-user rejection; no deletion on quota event; cleanup respects retention and ownership.

## WF-05 — Free editor, preview, export and branding

### Approved limits

- Basic editing remains free. One free 420p preview per project, max 30 seconds. High-quality export is quoted in credits and confirmed before render.
- Free account: one basic brand kit. Premium template or additional kit is presented with a credit price and requires confirmation.
- Only a successfully delivered usable preview consumes the one-preview allowance. Failed attempts do not consume it, but backend retry/abuse safeguards prevent repeated costly failures. Settings changes do not reset the allowance.
- For a transient preview-render failure, allow one automatic retry in the same action. Never retry permanent failures; stop after the retry fails. A delivered, validated, stored and user-accessible preview alone counts as usable.
- A failed paid export with no usable deliverable refunds credits within the approved quote; Vivid absorbs provider costs. Completed exports remain until explicit user deletion and count toward storage.
- Export quote shows output settings and one total credit amount, not internal provider costs. Purchased premium templates unlock account-wide only when the license permits; additional brand kits each require a confirmed quote.
- Editing/basic timeline manipulation should not call AI providers. AI regeneration is a separately quoted generation.
- At storage limit, block uploads; preserve user files.

### Current source alignment and gaps

- `docs/EDITOR_AND_ASSET_LIBRARY_PLAN.md` says editor timeline saves to project metadata and FFmpeg is the canonical renderer. Preview render is explicitly described as not spending generation credits; it still consumes compute/storage and can incur egress.
- Parent audit reports a preview-render route/job path but hosted render is unverified. Existing plan's preview limit differs from approved product limit (one per project/30 seconds), so change needs backend counters/admission and UI messaging.
- Full-quality export credit quote and premium-brand credit unlock are product-approved but their quote/payment contracts were not verified. Do not fake supported routes.
- Measure render, storage, failed render/retry and delivery/download costs before pricing full-quality exports. Show and confirm an export quote before rendering.
- Give each premium kit/template a separate credit quote and require confirmation; browsing or previewing never charges. Verify asset licensing before listing it.
- Block quotes above configured provider-cost exposure limits. If cost cannot be bounded, offer a lower-cost supported configuration or say generation is temporarily unavailable. Enforce per-generation and per-account daily exposure caps atomically; exact values and reset timezone require measured cost data.
- Duplicate export requests with equivalent project + settings must reuse an in-progress or completed result. Define a canonical identity from all output-affecting settings (at minimum project/master revision, aspect ratio, resolution, format, and relevant quality/options) before implementation. A new master revision or deliberately changed setting may create a new export, but it must have a fresh quote/approval if chargeable.
- Brand-kit CRUD exists, but premium templates, kit counts/entitlement and credit-priced unlock are not proven by existing CRUD.

### Acceptance

- Free preview quota enforced server-side even under concurrent requests and refreshes; rejected second preview has clear reset/upgrade choice.
- Preview render status is explicit; it never promotes/replaces master output or changes project readiness improperly.
- Export quote states resolution, duration, format, credit total and whether rendering/storage cost is included; require confirmation.
- Premium kit/template requires authorized credit purchase/charge and owner-scoped asset resolution; no client-supplied S3 key.
- Basic edits do not spend generation credits; regeneration does.
- Tests: preview single-flight/quota, free-vs-paid entitlement, export quote approval, duplicate export render, storage/egress accounting, branding authorization and credit reversal on failure.

## WF-06 — Admin resolution for inconclusive provider outcomes

- **User state:** generation remains “under review”; reserved credits stay held; UI explains that Vivid is checking whether the provider accepted the work. No automatic retry/refund.
- **Submission rule:** an ambiguous provider timeout is not retried. Persist an attempt identity before network submission, preserve provider request identity when received, and reconcile by provider request/attempt identity. Provider adapters must not hide/retry ambiguous outcomes.
- **Queue and roles:** create a persistent review item immediately, initially “automatic reconciliation in progress”; alert an admin only after 30 unresolved minutes. Only `admin` may make the initial resolution. `support`/`operator` may inspect and add evidence but cannot settle credits. Backend checks signed roles on every resolution/settlement request.
- **Admin action:** after reconciliation evidence is reviewed, an authorized Vivid admin records one permitted resolution (provider accepted/attach to existing job; definitively not accepted/refund; confirmed completed/settle within approved quote; still inconclusive/remain held/escalate). Exact enum/state transitions must be aligned to current generation state model before implementation.
- **Cost rule:** if a provider cost is confirmed but Vivid cannot deliver a usable result, refund user credits within the approved quote and record the provider spend as Vivid's cost.
- **Usable result:** validate the output, save it to Vivid storage, and confirm the user can open/download it before treating it as deliverable. This is a technical availability check, not a subjective quality promise.
- **Security/audit:** persist the item, generation/attempt link, age, reconciliation status and evidence history. Initial resolution is admin-only with actor/time/reason/evidence reference; a later correction changing settled credits requires approval by a different admin. User cannot self-resolve or trigger a paid retry from the uncertain state.
- **Existing contract:** parent audit found no matching operator resolution route in reviewed router inventory. Proposed capability; do not invent an existing endpoint in the UI.
- **Acceptance:** unauthorized users denied; each resolution is idempotent and audited; duplicate/out-of-order callbacks cannot reverse a resolution or double-refund; unresolved stays held and visible.
- **Tests:** admin authorization, each terminal branch, duplicate resolution, late callback, charge/refund exact-once, user status and notification.

## WF-07 — Cancellation that remains unresolved

- At 30 minutes after a cancellation request with no confirmed final provider outcome, show “under review,” keep the remaining reservation held, and create a persistent admin queue item. Email the admin when configured; deduplicate the alert.
- Target an admin to start review within one business day. Separately, update the user after 24 elapsed hours unresolved, including weekends and holidays. Record notification attempts and outcomes; email-failure recovery remains open.
- Do not refund because the user requested cancellation or because a worker/provider response is missing. Settle only from confirmed provider outcome or an audited admin resolution based on reconciliation evidence.
- **Approved lost-queue recovery (D1):** after a configurable 60-minute minimum, the reconciliation sweep may settle as an unsubmitted cancellation only if `provider_request_id` is absent, no `SUCCEEDED` attempt exists, and no live submission claim exists. Re-read status, timestamp and all evidence under the same row lock/transaction that refunds. A missing provider ID alone is insufficient. The configured expiry is clamped to at least 60 minutes and to the active submission-claim lease; successful settlement records `settled_by="reconciliation_sweep"`.
- Duplicate/out-of-order callbacks cannot reverse a settled cancellation, charge, refund or admin decision. A correction is a separate audited admin action.
- Verification: cancellation age uses durable `requested_at`; scheduler includes cancellation-requested rows; queue/alert is deduplicated; concurrent sweeps create one refund; late provider submission, succeeded attempt, provider ID or live claim prevents expiry settlement.

## WF-08 — Temporary upload cleanup

- After 24 hours, cleanup may remove only temporary uploads proven unreferenced and never attached to a project. Project assets remain user-controlled and are excluded from this cleanup.
- Before deletion, verify owner/project references and object identity. If reference status cannot be established, preserve the object and surface it for reconciliation; never infer “orphan” only from object age.
- Cleanup is idempotent: rerunning it cannot delete referenced content or produce inconsistent usage accounting.
- Issue a durable temporary-upload record when creating each presigned upload; mark it attached atomically with the project asset reference. Verify actual file contents before accepting it as a usable asset. Invalid/mismatched content must not be passed to a provider.
- If validation fails, block project attachment and provider use, return a clear actionable error, and let the user upload a replacement. Keep the invalid object tracked as unattached; delete only after the approved expiry and reference checks.
- If the object/reference state cannot be proven, preserve it for review rather than deleting it.
- Verification: attach-vs-cleanup race, duplicate sweep, stale presigned upload, ownership isolation and partial object deletion; no real S3 lifecycle behavior is inferred from source.

## WF-09 — Partial multi-scene production settlement

- Preserve each completed scene that passes the usable-result rule (validated, saved in Vivid storage, available to the user). Do not discard usable completed scenes because another scene failed.
- Reconcile user credit charge against the immutable accepted quote. Charge completed scenes only when that quote explicitly listed per-scene prices; refund unavailable/unperformed work within the approved total.
- If the accepted quote has no per-scene price breakdown, do not derive a partial price from provider cost or internal estimates. Preserve usable outputs, pause settlement for review, and keep unsettled credits held. Ask the user to approve a clearly priced partial quote or choose a refund; do not charge partial work without that approval. Record the review and any later settlement in the audit trail.
- Keep usable scenes openable and downloadable during review. A partial quote covers only completed usable scenes, uses a versioned published per-scene price list, shows the scene-by-scene breakdown, and cannot exceed the original accepted quote. If no valid price fits the cap, offer a refund. Any retry is a separate quote and confirmation.
- If the user chooses a refund, reverse all credits charged or held for that production and preserve usable scenes. If the user does not respond within 7 days after receiving the valid prompt, perform the same full refund. Record prompt delivery, deadline, reminders, price-list version, user choice and ledger settlement. Refund exactly once; late acceptance after settlement cannot charge or automatically reopen that production.
- Send reminders on day 3 and one day before expiry. Start the seven-day clock only after the valid offer is durably saved and accessible to the correct user in Vivid; record the exact creation time and deadline. Email is a reminder only and does not gate the clock.
- Freeze the published price-list version and exact line amounts into the offer. Acceptance and timeout refund must use one atomic state transition and authoritative server time: the first valid settlement committed before expiry wins. Once refunded, the offer is expired; late acceptance requires a fresh quote and cannot reopen or charge the old production.
- Acceptance must commit strictly before the stored deadline according to authoritative server/database time. At equality or after expiry, reject acceptance and permit timeout refund; serialize both outcomes through the same locked/atomic transition.
- Only an authorized admin may approve a financial outcome; support/operators may investigate and explain. Review starts only when an admin accepts the case and records an initial action, actor and timestamp. Target review start is within one business day (start target, not resolution guarantee). If missed, escalate to the admin backup/lead, record the miss and escalation time, and keep the case open without settling credits.
- Keep offer-save and refund retries as separate policies. For each current policy, attempt immediately, then after 1, 3 and 7 minutes (four attempts at approximately 0, 1, 4 and 11 minutes); at 15 minutes unresolved, create a persistent admin escalation. Reuse the same offer/refund identity. Stop automatic retries after escalation; further retries require an authorized admin, with idempotency and audit logging.
- An initial admin review must record an actionable next step, actor and timestamp. Update the user when the one-business-day review target is missed, then on meaningful changes and settlement. Show “Refund processing” until ledger confirmation and preserve access to usable scenes. Preserve evidence until settlement is confirmed.
- Define escalation recipients/channels and verify user notification delivery and retry behavior.
- Never exceed the user's accepted quote. Record provider spend separately from user-credit charges; settle/refund idempotently.
- Calculate partial quotes only in the backend from an immutable, versioned catalog keyed by model, duration, resolution and other billable settings. Reject unsupported combinations; do not use a nearest-price fallback. Round each scene up to whole credits before summing so line items equal the total.
- Freeze the scene IDs/settings, catalog version, line amounts, total, original cap, unit, offer identity, creation time and expiry in the offer. Existing offers retain their prices if the catalog is corrected; corrections are separate, explicit and audited.
- Store refund reversals linked to both original scene charges and the settlement case; never rewrite original ledger entries. Keep a durable settlement record with the partial offer and case state. Validate state transitions server-side.
- Keep an unassigned persistent admin queue. Admin acceptance records owner, actor, timestamp and an actionable review step. One-business-day targets use the configured Vivid operations timezone and maintained weekday/holiday calendar; persist the calendar/timezone basis and handle daylight-saving changes.
- A resolution records provider attempt/request evidence, usable-output verification, frozen quote snapshot and decision reason. If evidence cannot be obtained, record it as unavailable, not passed.
- Persist notification work and a deduplication identity before existing background workers deliver it. Notification retries must not repeat or roll back financial settlement.
- Retain settlement/audit and duplicate-protection evidence for the financial record's retention period, subject to legal rules; data deletion must preserve the minimum lawful evidence needed to prevent replay.
- Verification: mixed scene success/failure, output availability, quote snapshot with/without per-scene amounts, duplicate callbacks, admin review, exact-once credit ledger and no charge above cap.

## API and evidence policy

Exact route/method/request/response contracts must be confirmed in current source for every ticket. The two audits are source-level and explicitly incomplete. They did not run tests/services, access DBs, or verify hosted provider/payment/storage behavior. Any contract not found in source must be written “proposed/unknown,” not presented as implemented. Preserve architecture: FastAPI + core/Alembic, Next/Prisma auth schema, Redis/ARQ workers, Fal/Modal, private S3.
