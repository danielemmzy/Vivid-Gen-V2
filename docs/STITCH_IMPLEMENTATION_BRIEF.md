# Stitch implementation brief — Vivid Gen V2 launch

**Use:** Design agreed launch behavior only. Stitch is a visual reference; do not invent routes, APIs, provider capabilities or cost figures.  
**Source export:** `design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/`.  
**Evidence:** Parent audit read all 54 `code.html`/paired screenshots and classifies this as a non-exhaustive source/design audit. Keep unsupported mock data out of production UI.

## Design direction

- Reuse the VividGen Studio Engine design reference for content-first creation and simple user language; use Obsidian Ledger only for actual credits/usage tables.
- Respect keyboard focus and contrast even where Stitch design files suggest removing focus rings.
- One main next action per view. Use visible USD/credit cost semantics consistently; don’t expose internal provider IDs or hardware telemetry.
- Never display fictional percentage, ETA, GPU/VRAM/FPS/loss metrics. Show only backend-supported state and label estimates.
- All paid actions show an understandable summary, total credit quote, estimate certainty, and confirmation before the side effect.

## Launch screens/journeys

### 1. Free welcome / plan limits

- **Route:** use current dashboard/create route after confirming actual route graph. No new route is asserted here.
- **Purpose:** explain one-time 30-day trial, one low-cost video, one Director plan, one active project, one basic brand kit, one 420p/30s preview, one concurrent free job.
- **Controls:** create video, create project, view limits/credit balance, archive project, choose pack after limit.
- **States:** grant available, grant exhausted/provider credits depleted, expired, provider unavailable. Never imply free video is available when budget gate is closed.
- **Backend:** grant source/expiry and account entitlements not verified as matching all approved decisions; implementation dependency.

### 2. Generation quote and confirmation dialog/screen

- **Purpose:** show what will be generated and maximum credits before submit.
- **Summary:** output type, selected model or “approximate estimate,” duration/count/resolution/audio, inputs, total credits, free vs purchased balance effect, and cost explanation/warning where applicable.
- **Controls:** Confirm and generate; choose lower-cost quote; change settings; cancel.
- **States:** quote loading, exact/approximate, stale/rate changed, insufficient credits, unsupported model, generation disabled, failed quote.
- **Rules:** a changed quote requires reconfirmation; same intentional retry keeps idempotency key; changed settings require new key/quote; no silent fallback. After confirmation, no unexpected surcharge.
- **Route/API:** current generation route(s) are source verified by audits; quote-version endpoint/fields are proposed or unknown until source contract is confirmed.

### 3. Generation detail — processing, retry, cancellation and uncertainty

- **Existing analogous route:** `/generations/[id]`.
- **Purpose:** show actual state and safe next action.
- **Controls:** cancel only when allowed; retry/new attempt only with new quote after terminal permanent failure; open support/review state.
- **States:** queued, processing, cancellation requested, cancelled (confirmed zero-cost refund), too late/cannot cancel, completed, transient retry, failed/refunded, submission outcome unknown/reconciliation, under review after 30 minutes unresolved.
- **Copy:** clearly distinguish “requesting cancellation” from “cancelled”; uncertain provider result keeps credits held and shows “under review”; no promised refund until confirmed. If provider cost is confirmed but no usable result can be delivered, refund user credits within the approved quote; Vivid records/absorbs the provider cost. A usable result is validated, saved to Vivid storage, and available to open/download.
- **Admin workflow contract:** uncertain submission creates a persistent queue item immediately (“automatic reconciliation in progress”); alert admin only after 30 minutes unresolved. For cancellations, 30 minutes unresolved means under review with held credits and a persistent item. Admin initial resolution is `admin` only; support/operator may investigate. Target review start is one business day; user gets an update after 24 elapsed hours including weekends/holidays.
- **D1 cancellation recovery:** after the configured minimum (default 60 minutes), refund only if no provider request ID, no succeeded attempt and no live submission claim; backend rechecks under row lock. Do not promise automatic refund in the UI before the server settles it.
- **Do not design:** fake hardware logs, real-time loss/FPS/ETA, or automatic refund on a cancellation request.

### 4. Project/storyboard budget approval

- **Existing analogous route:** `/projects/[id]`; route-backed details must be confirmed from current page.
- **Purpose:** user reviews AI Director scenes, then approves the full production total.
- **Controls:** edit plan; view total and per-scene estimate; start production; change settings/get new quote; cancel.
- **States:** planning queued/running/failed/retry; budget quote; approval; running; pause for changed remaining quote; failure/resume; completed.
- **Rules:** one free Director plan; free users one active project. Provider cost change before next scene pauses and requires approval. Don't auto-start additional paid scenes beyond approved cap.
- **Duplicate safety:** a repeated project-create request after a lost response returns the same project and plan job. Active shot submit/regenerate returns the current job; after it terminates, deliberate regeneration is a new quote/confirmation.
- **Backend:** plan-job support exists in source per addendum; exact quotes, grant limits, and race-safe budget reservation must be implemented/verified.

### 5. Projects library, archive and storage full

- **Existing analogous route:** `/projects`.
- **Controls:** create, search only where backend supports it, open, archive/unarchive if implemented, view storage usage, explicit delete if supported.
- **States:** empty, list, one-active-project limit, storage warning/full, upload rejected, archived project still consuming storage.
- **Upload cleanup:** only temporary uploads verified unreferenced and never attached may be removed after 24 hours; never present cleanup as deletion of project assets.
- **Upload validation:** do not show an upload as ready until actual file contents are validated; a successful presigned PUT alone is insufficient.
- **Invalid upload:** block attachment/provider use, explain how to fix it, allow replacement; cleanup follows the 24-hour temporary-upload/reference rule.
- **Duplicate safety:** replaying the same create-project intent returns the same project; it must not create a second project or paid Director plan.
- **Copy:** archiving frees active-project slot but does not free storage. At quota, block new upload and offer user-controlled choices. Never imply auto-deletion.
- **Backend:** archive route not verified by parent audit; label design as proposed until contract exists.

### 6. Credits and packs

- **Existing analogous route:** `/credits`.
- **Purpose:** show free/purchased balances, expiry, reservations, purchases and plain ledger history.
- **Controls:** choose one of three pack sizes; initiate configured checkout; inspect usage.
- **Rules:** spend expiring free credits first; free grant expires in 30 days; purchased credits do not expire after legal review. No subscription/autorefill at launch. Do not use Stitch's sample prices or fake invoices/tax values.
- **States:** no packs configured/checkout unavailable; low balance; checkout pending/success/fail; grant expired; purchase callback pending.
- **Backend:** existing Polar credit grant path is source-reported; production products and exact pack contract are unconfigured/unverified.

### 7. Editor, preview and export

- **Existing analogous route:** project editor inside `/projects/[id]` (verify current navigation).
- **Controls:** browser-based basic edit; request one free preview/project at 420p and max 30s; full-quality export with credit quote/confirmation; download when ready.
- **States:** dirty/saving; preview rendering/ready/failed/limit used; export quote; approval; queued/rendering/failed/completed; stale export.
- **Duplicate safety:** equivalent export retries reuse one active/completed export. The design must not suggest repeated clicks create additional renders or charges.
- **Export identity:** project/master revision plus every output-affecting setting identifies a reusable export; a changed identity may create a new export with a new quote/approval when chargeable.
- **Copy:** preview uses Vivid compute/storage even though it spends no generation credits. Full export price shown before render. No fake render telemetry.
- **Backend:** editor timeline/FFmpeg/render jobs exist in source/docs; preview limit and paid export quote/credit behavior remain dependencies.

### 8. Brand kits/library

- **Existing analogous route:** `/brand-kits` (CRUD parity incomplete); editor asset library route/state must be checked.
- **Free:** one basic kit.
- **Paid:** premium template/extra kit shown with credit quote and confirmation.
- **States:** no kit, basic kit, premium lock, quote, unlock pending/success/fail, ownership/access denied.
- **Backend:** existing brand-kit CRUD does not establish premium entitlement/credit purchase. Do not draw team-shared kits or roles for launch.

## Stitch export screen classification

- Use as design input: dashboard, create, generation detail, project/storyboard, projects library, credits, brand kits, editor/preview/export.
- Design-only/future unless separately approved and backed by API: provider cost reconciliation dashboard, compute metering, invoices/autorefill/subscriptions, team seats/permissions, API keys/outgoing webhooks, custom domains, camera ingest/offline buffers, asset vault, extended render telemetry and workspace ownership transfer.
- Team seats, API keys/webhooks, provider-cost dashboard and camera/offline ingest are explicitly excluded from launch by PD-29.
- **Admin surface gap:** admin reconciliation/resolve UI is required by approved policy but has no verified existing route. Design it only after backend contract and admin authorization model are defined; it is a new implementation dependency, not an existing Stitch screen.
- Exact screen-to-route controls and screen count stay as documented in `docs/audits/2026-12-04_V2_PRODUCT_WORKFLOW_GAP_AUDIT.md`; the inventory is not runtime parity proof.

## Accessibility and handoff acceptance

- Keyboard-visible focus, accessible labels/announcements, no color-only statuses, reduced-motion support.
- Loading, empty, success, validation, failure, retry, cancellation-requested, uncertain/manual-review and terminal states included where applicable.
- Stitch must annotate which control calls an existing verified route vs depends on proposed backend work. No invented endpoint or response fields.
