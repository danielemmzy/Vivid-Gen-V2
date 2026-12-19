# Vivid Gen V2 launch product workflows

**Status:** Product policy synthesized from approved decisions PD-01–PD-109. This is an implementation spec; it does not claim that the workflows are implemented or production verified.

**Decision source:** `docs/PRODUCT_DECISIONS.md`
**Workflow detail:** `docs/WORKFLOW_SPECIFICATIONS.md`
**Implementation tracking:** GitHub issues #7, #12–#17, #22 and V2-012–V2-018 in `docs/TICKET_BACKLOG.md`
**Verification tracking:** `docs/VERIFICATION_MATRIX.md`

**Published spec issue:** [#33](https://github.com/danielemmzy/Vivid-Gen-V2/issues/33)

## Problem Statement

Vivid users need to know what a generation or edit will cost, what happens if a provider or renderer fails, and whether their credits and media are safe. Today the product decisions span many workflows, while some existing UI actions and backend contracts do not yet prove those promises. Missing idempotency, uncertain provider outcomes, quota races, unverified uploads, and unclear partial-production settlement could cause duplicate work, unexpected charges, lost files, or misleading status.

The product also needs a launch plan that is affordable for a startup. Free access, credit amounts, storage quota, and paid prices cannot be set responsibly until actual provider, rendering, storage, egress, payment, and support costs are measured. Product behavior can be specified now; numeric prices, limits, and some release gates remain dependent on evidence and external review.

## Solution

Deliver one coherent, server-enforced workflow for account entitlements, quotes, credit reservations and settlement, project production, uploads, storage, previews, exports, notifications, and recovery. The interface must show a clear summary and one total before paid work; the backend must enforce the same rules under repeated requests, concurrent tabs, worker restarts, callbacks, and failures.

Use the existing V2 architecture: FastAPI owns product APIs and `core` data, Alembic owns product migrations, PostgreSQL transactions enforce state and financial invariants, Redis/ARQ carries durable background work, private S3 stores media, and Next.js owns authentication UI and user/admin experiences. Keep auth schema ownership with Prisma. Do not add a competing database, queue, provider layer, or payment stack.

## User Stories

1. As a new user, I want to understand the free allowance and its limits before I start, so I can try Vivid without an unexpected charge.
2. As a free user, I want one basic brand kit and one active project, so I can experience the workflow within a bounded allowance.
3. As a free user, I want to archive a project to free my active-project slot without losing its files, so I can start another project while understanding archived storage still counts.
4. As a free user, I want one eligible low-cost video action and one free Director plan per account, so creating another project cannot reset my free entitlement.
5. As a free user, I want only eligible models/settings offered and enforced by the backend, so changing a request cannot select a more expensive unsupported option.
6. As a user, I want a generation summary and exact credit quote before confirming, so I know what will happen and the maximum I can be charged.
7. As a user, I want a changed quote to pause and ask for approval or offer a new quote, so Vivid never adds an unexpected charge after I confirm.
8. As a user, I want trial credits spent before purchased credits, so I can use the expiring allowance first.
9. As a user, I want only one video job at a time on the free plan, with that limit enforced across tabs and repeated requests, so accidental clicks cannot start extra work.
10. As a user, I want repeated requests after a lost response to return the original project/job/export, so network retries cannot duplicate work or spend credits twice.
11. As a user, I want an active shot submission to be reused on accidental repetition, while a deliberate regeneration after completion gets a fresh quote, so retries and new work are distinct.
12. As a user, I want one bounded automatic retry for a confirmed transient generation failure and no automatic retry after an ambiguous provider timeout, so Vivid does not make a second billable submission unknowingly.
13. As a user, I want unresolved provider outcomes to remain under review with credits held and a clear explanation, so I am not charged or refunded based on a guess.
14. As a user, I want a usable result to mean validated, saved in Vivid storage, and available to open or download, so provider-reported completion alone does not settle my charge.
15. As a user, I want a confirmed provider cost with no usable result to be absorbed by Vivid within my approved quote, so I do not pay for unavailable work.
16. As a user, I want usable scenes to remain accessible after partial production failure, so successful work is not withheld while settlement is resolved.
17. As a user, I want a partial quote to include only completed usable scenes, use the published per-scene catalog, show rounded line items, and stay within the original quote cap, so I can understand and approve the price.
18. As a user, I want to choose a valid partial quote or a full refund, with no invented partial price, so I never pay for unapproved work.
19. As a user, I want an unanswered valid partial offer to remain available for seven days with reminders on day three and one day before expiry, then refund automatically, so credits are not held indefinitely.
20. As a user, I want “refund processing” shown until the credit ledger confirms settlement, so the interface does not claim a refund that has not happened.
21. As an administrator, I want persistent review cases, evidence, ownership, actionable review steps, deadlines, escalation, and an immutable audit trail, so unresolved provider and billing cases cannot be forgotten or changed silently.
22. As a support/operator user, I want to investigate and attach evidence without making financial decisions, so settlement authority stays with authorized admins.
23. As an administrator, I want a different authorized administrator to approve any later correction to a settled charge/refund, so financial corrections have separation of duties.
24. As a user, I want to see storage by category across uploads, generated scenes, exports, derivatives, archived files, and trash, so I can understand the quota.
25. As a user, I want upload size reserved before a presigned URL is issued and reconciled against the actual uploaded file before attachment, so concurrent uploads cannot overrun my quota.
26. As a user, I want invalid, oversized, or over-quota uploads rejected with a clear way to free space and retry, so untrusted client metadata cannot create unsafe or unaccounted assets.
27. As a user, I want files I delete to remain recoverable for 30 days and count against quota until permanent deletion, so I can recover mistakes while seeing their storage impact.
28. As a user, I want restore to fail safely when there is insufficient quota, and “Empty trash” to require clear irreversible-action confirmation, so Vivid never silently deletes or moves other files.
29. As a user, I want one warning each time my total usage crosses upward through 80%, 95%, and 100%, so I can act before or when storage work is blocked without notification spam.
30. As a user, I want durable in-app warnings and bounded email retries with delivery status, so email outages do not hide a warning or block storage actions.
31. As a user, I want account deletion to show pending media cleanup and required financial records, and completion only after verification, so I understand what is being deleted and retained.
32. As a free user, I want one 420p preview per project of at most 30 seconds, so I can inspect an edit before committing to a full-quality export.
33. As a free user, I want one automatic retry only for a transient preview-render failure, so a permanent failure does not trigger repeated cost.
34. As a user, I want paid exports and premium kits/templates to show a current quote and require confirmation, so browsing or previewing never spends credits silently.
35. As a user, I want completed exports retained until I delete them and counted in storage, so finished work remains available with a visible storage cost.
36. As a user, I want editing to remain available when generation or storage quotas are reached where it creates no new stored media, so I can continue working with existing assets.
37. As an operator, I want generation/Director exposure capped per action and per account-day using a conservative upper cost bound, so one expensive request or repeated activity cannot create uncontrolled losses.
38. As an operator, I want free access and paid pricing enabled only after provider grants/budgets and actual operating costs are verified, so launch economics are based on evidence rather than guessed credit amounts or margin percentages.

## Implementation Decisions

- The approved product rules are recorded in PD-01–PD-109. Keep that decision log authoritative; this spec groups the rules into implementation workflows and does not silently amend them.
- Server APIs, not browser state, own eligibility, quote calculation, credit reservations, entitlement consumption, retry classification, quota admission, state transitions, and settlement. User confirmation is bound to a frozen quote/action snapshot.
- Use the existing stack and ownership boundaries: FastAPI and PostgreSQL `core` for product behavior, Alembic for product schema, Redis/ARQ for background jobs, private S3 for media, Next.js for user/admin flows, and Prisma only for auth-owned data.
- **Quote and generation:** build a quote from an allowlisted model and exact billable settings; show a concise generation summary and one total. Bind approval to the quote version and request fingerprint. If a price/settings change, pause and request explicit approval or offer a fresh quote. Block unknown/unbounded provider cost. Never charge above the approved cap.
- **Credits and entitlements:** spend free trial credits before purchased credits. Grant the one-time free Director entitlement per account; consume it only after a valid plan is saved, even if discarded. A failed attempt does not consume it; retry of the same intent reuses the same identity. Free video is enabled only by a verified applicable provider grant or approved Vivid spend budget. Starter credits and allowlisted settings are set only after cost measurement and require email verification plus abuse controls.
- **Idempotency:** retain each action key or safe tombstone/fingerprint for the lifetime of its associated retained record. Bind it to user, operation, and canonical request data; reject same-key changed data. Concurrent or replayed project, planning, shot, generation, and export requests return the existing action/result. A deliberate new action uses a new key and quote.
- **Provider safety:** persist attempt identity before submission. Do not retry when acceptance is ambiguous; reconcile by attempt/provider identity and keep credits held. Create persistent admin review work. Admin decisions are audited; support/operators investigate only. A different admin approves any later settled-financial correction. Duplicate/late/out-of-order callbacks cannot reverse settled outcomes.
- **Settlement:** provider cost and user-credit ledger are distinct. If a provider charged but no usable result is delivered, refund within the user-approved quote and record Vivid's cost. Partial productions preserve usable scenes; absent a valid published per-scene quote, pause settlement and offer user-approved resolution/refund. Partial offers freeze catalog version/line values, cap at the original quote, remain valid seven days from persisted user-visible availability, and expire strictly at the deadline. Approval and refund use one atomic decision; expiry/refund wins make late acceptance invalid. No response triggers full refund after seven days with reminders on day 3 and one day before expiry.
- **Recovery and notifications:** create durable review/notification records before delivery. Offer save and refund settlement have separate bounded retry policies; identities remain stable across retries. Initial retry schedule is immediate, then 1, 3, and 7 minutes, with escalation at 15 minutes; stop automated retries after escalation until an admin acts. Refund remains pending until ledger-confirmed. Review starts only when an admin records an actionable step; missed one-business-day start target escalates. Business days use configured operations timezone and maintained holidays. Notify users after a missed review target and on material changes/settlement.
- **Upload and storage:** reserve declared bytes before presign; track every temporary upload; validate actual object size and content before attachment/use; reconcile or release reservation only on confirmed outcomes. One account-wide quota includes persistent uploads, scenes, exports, derivatives, archived files, and trash. Show category breakdown. At quota, block new work that creates stored files but preserve existing access, downloads, and editing that creates no stored file. Never delete content automatically to create room.
- **Trash and deletion:** keep user-deleted files recoverable for 30 days while charged to quota. Restore only if quota permits. Empty-trash requires explicit irreversible confirmation. Permanently delete only eligible and reference-checked objects, retry safely, and report completion after verification. Confirmed account-deletion consent promptly queues media cleanup and shows pending status; retain only minimal financial/deduplication evidence required by applicable law.
- **Storage warnings:** compute from all persistent quota-counted categories. Emit one in-app warning per upward crossing of 80%, 95%, and 100%; reset that threshold only after usage falls below it. Email is optional/configured, retried a bounded number of times, and tracked separately; email failure cannot block storage changes or erase the in-app warning.
- **Free preview/export/branding:** one 420p preview up to 30 seconds per project; only validated, saved, user-accessible output consumes the allowance. A transient render failure gets one automatic retry; a permanent failure gets none. Basic editing and one basic brand kit remain free. Full-quality export and each premium template/extra kit need a displayed quote and confirmation; template purchase unlocks account-wide only when its license allows. Equivalent exports reuse active/completed work. Completed exports remain until user deletion and count toward quota.
- **Pricing and launch gates:** measure provider calls/retries, Director usage, render, storage/egress, payment, and support costs before selecting starter credits, credit packs, currency, full-quality export and premium-kit prices, storage quota, or numerical exposure limits. The desired 6–10% per-generation margin is not approved as a hard launch rule; model measured contribution margin and startup runway before deciding. Competitor retail prices are not proof of provider costs or private margins. Apply only verified provider grants/approved spend budgets. Do not enable paid generation/payment effects before provider config, signed webhook security, idempotency, and credit reconciliation are verified.
- **Unsupported features:** team seats, shared credit pools, public API keys/webhooks, provider-cost dashboards, camera/offline ingest, and other Stitch-only features remain out of launch scope until separately approved and backed by functioning APIs.

## Testing Decisions

- Test observable contracts and user-visible state, not private implementation details. The highest useful seam is an authenticated FastAPI request through the real transaction/queue boundary with isolated PostgreSQL and Redis/ARQ plus deterministic fake provider and object-storage adapters. Add browser-level tests only for critical quote/confirmation, upload, status, and admin review journeys.
- Use the repo's existing FastAPI unit/integration tests, PostgreSQL concurrency coverage, fake-provider generation tests, and Next.js component/action tests as prior art. No live provider, payment, mail, or production S3 service is needed for routine safety tests.
- Verify quote approval binds the exact request and rejects changed payloads; concurrent replay yields one project/job/reservation/export; keys remain protected for the associated record lifetime.
- Fault-inject provider accept-then-timeout, rejection, duplicate/out-of-order callbacks, missing/invalid output, worker restart, cancellation race, and provider charge without a usable stored result. Assert no blind resubmit, no overcharge, exactly-once refund/capture, durable review, and honest UI status.
- Verify partial production acceptance versus expiry/refund races, frozen price-list snapshots, unsupported catalog combinations, per-scene round-up and sum, seven-day deadline, reminder dedupe, completed-scene access, and late acceptance rejection.
- Verify one-time grant and Director entitlement under concurrency; email verification; allowlisted model/settings; one free job; daily/per-action exposure caps and safe upper-bound admission; no provider enqueue if blocked.
- Verify upload quota reservation races, actual-size reconciliation, malformed/oversized file rejection, cross-account ownership, upload-to-project attachment races, temporary cleanup/reference checks, and repeated cleanup safety.
- Verify category totals include all persistent files and trash; 30-day recovery/purge boundaries; restore-at-quota rejection; empty-trash failure/retry; upward threshold dedupe/reset; notification email failure isolation; and account deletion pending/completed truthfulness.
- Verify preview one-per-project semantics, transient/permanent classifier, exactly one retry, usable-output boundary, output duration/resolution limits, and that preview does not replace the master. Verify export/brand quote confirmation, equivalent-export reuse, failure refund, retention/quota, and licensing gates.
- These are required verification plans, not results. No tests, services, migrations, provider calls, or external storage operations were run for this spec.

## Out of Scope

- Implementing code, running migrations, or changing database state in this specification task.
- Enabling real paid generation, checkout, or provider calls before their release gates are proven.
- Choosing numeric prices, quota, credit amounts, spend caps, currency, legal retention, or hard margin target without measurement and required review.
- Building unsupported Stitch-only features listed above.
- Replacing the existing V2 database, queue, provider architecture, storage design, or auth ownership.
- Claiming exhaustive implementation or runtime verification from static source inspection.

## Further Notes

- Repo source inspection found the upload presign contract validates declared metadata but does not prove actual uploaded bytes/content before project attachment. Treat actual object validation, durable temporary-upload tracking, and quota reservation as implementation gaps until verified.
- The repo contains editor preview/render code, but source presence does not prove the approved one-preview entitlement, exact one-retry policy, hosted compute/storage economics, or delivery usability boundary.
- The review of source is bounded and static. Runtime behavior, hosted-provider pricing/grants, payment webhook configuration, S3 lifecycle/deletion, mail delivery, and production operations remain unverified.
- Numeric and external dependencies remain: starter credits and model allowlist; Director provider and cost; credit pack quantities/prices/currency/tax; storage quota and egress cost; export/template pricing and license; per-action/daily exposure thresholds; 6–10% target-margin viability; legal retention/deletion rules; notification recipients/provider reliability; and real hosting/provider costs.
- The Grill Me process is complete. The remaining open items are measurable implementation/release inputs, not another round of product-policy questions.
- Related existing implementation issues should be decomposed and linked, not duplicated: #7 generation/payment launch gates; #12–#14 production/history/credits; #15–#17 asset/storage/render/retry; #22 cross-cutting verification. New work should update those tickets or create narrowly scoped children only where the existing tracker has no equivalent.
