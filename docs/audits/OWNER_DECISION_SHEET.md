# Vivid Gen V2 — Consolidated Owner Decision Sheet

Scope: **only unresolved mandatory inputs.** Approved policies (PD-01–109) are not reopened. Every item below already has approved behaviour; the missing piece is a number, an external identifier, a legal position, or one product rule that must not be invented by engineering.

Producer checkpoint: `ad7e0e0` predecessor `f4db871` on `codex/performance-integration-clean` (2026-12-21).

## Approval-ready table (single view of all nine decisions)

`Value` is either a concrete policy engineering can implement now (marked **decidable**) or a number that must come from the owner/measurement (marked **needs input**, with the exact source). Engineering never invents prices, product identifiers, quotas or model choices.

| # | Decision | Current state | Exact value / policy to approve | Basis | Config affected | Customer-visible effect | Release gate |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Free video + starter grant (PD-02, 11, 62–64, 66, 88) | Fail-closed: production free-video admission disabled | **needs input:** (a) one model+settings combination; (b) its measured provider cost per successful render including retry overhead; (c) 30-day grant = measured cost rounded up to whole credits (PD-53). Until then keep admission disabled. | PD-63/88 forbid deriving the grant from advertised pricing | `entitlements` starter-grant config, generation admission gate, `/models` allowlist | Free trial unavailable | Blocks full release |
| 2 | AI Director entitlement + paid rerun (PD-03, 65, 86–87) | Free plan granted once per account, consumed on delivered-and-saved plan; paid rerun refused | **decidable now:** one supported Director model, bounded token budget per plan, paid rerun price = quote entry. **needs input:** the model id + measured token cost + rerun price. | PD-65/86/87 settle semantics; only model + cost missing | planning job model selection, entitlement consumption, rerun quote | Director free plan can be granted; paid rerun hidden as unavailable | Blocks full release |
| 3 | Quote catalogue, margin, exposure (PD-06–10, 51–53, 69, 70, 89) | Quote gate enforced; no catalogue → paid production/export refuse | **needs input:** per-scene price entries (model × duration × resolution), target margin, per-generation and per-account daily provider-cost caps. **decidable now:** one operations reset timezone = **UTC**, daily rollover at 00:00 UTC. | PD-08 makes the quote a hard ceiling; PD-70 needs one explicit reset rule | `generation/pricing.py`, `ProductionQuote`, `ProductionBudgetService`, exposure counters | Paid production stays unavailable with an explicit price-required message | Blocks full release |
| 4 | Credit packs / currency / Polar ids (PD-01, 12, 67, 68) | Checkout refused; signed-webhook reconciliation + replay protection exist | **decidable now:** three one-time products, no subscriptions, one currency printed on every quote/receipt, refunds mapped by the original pack id, `medium` = highlighted pack. **needs input:** three pack quantities, three prices, launch currency, three Polar product ids. | PD-01/12 settle the shape; identifiers must be provisioned | checkout creation, webhook reconciliation, ledger provenance, `/credits` | Top-up unavailable with a gated panel | Blocks full release |
| 5 | Account storage quota (PD-18, 71, 74–76) | Usage reported, quota advisory (`account_quota_bytes` = unconfigured) | **decidable now:** one configurable account-wide byte limit, 30-day trash window, warnings at 80/95/100%, never auto-delete. **needs input:** the byte number (or egress-cost basis). | PD-71/74 fix scope, PD-76 forbids deleting work | `storage/usage.py`, upload admission, `/uploads/storage-usage`, storage screen | Usage shown without a limit | Blocks full release |
| 6 | Export + premium asset pricing/licences (PD-15, 16, 72, 73, 79–85) | Paid export/premium unlocks fail closed | **decidable now:** failed-preview retry capped at **one attempt per project** (matches the one successful preview entitlement); licence text published with each premium entry; fail closed without a catalogue entry. **needs input:** full-quality export price, kit/template prices, per-asset licence grant (account-wide vs single use). | PD-79 needs a concrete retry bound; PD-84 forbids implying broader rights | `export/service.py` pricing gate, `asset_library/catalog.py`, preview admission, editor export UI | Export sheet shows “price and approval required” | Blocks full release |
| 7 | Archive / ownership transfer / workspace defaults (PD-14, 56, 77, 78) | **Implemented this checkpoint:** archive + restore with the PD-77 rule (`409 PROJECT_ARCHIVE_CONFLICT`, no auto-archive). Ownership transfer and workspace defaults have no backend contract. | **decidable now:** archive label/wording as shipped (“Archive” / “Archive or finish another active project before restoring this one”); settlement deadlines **UTC, Mon–Fri** until a holiday calendar exists. **needs input:** confirmation that ownership transfer + workspace defaults stay out of launch. | PD-77/78 already fix the rule | project endpoints/UI, settlement deadline calc | Archive available; the two excluded screens stay hidden | No (archive done) |
| 8 | Notifications + retention + credit expiry (PD-56, 57, 59, 61, 97, 107, 108) | Durable in-app notifications exist; no outbound delivery | **decidable now:** capture-only delivery for acceptance; purchased credits non-expiring; finance records retained for the accounting period. **needs input:** alert recipients/channels and the legally required retention period. | Delivery config + legal retention are operator/legal authority | notification adapter, admin alert routing, retention job, ledger expiry | None (no customer journey depends on it) | Deploy only |
| 9 | Invoicing and tax presentation (PD-68, 61) | Polar receipts only | **decidable now:** launch with Polar-issued receipts, no generated tax invoices. **needs input:** confirmation that every launch jurisdiction accepts provider receipts. | No invoicing contract exists; inventing fields creates legal exposure | customer portal, purchase confirmation, account settings | Receipt from payment provider | Deploy only |

Engineering continues unrelated implementation while these are pending: nothing above blocks the archive contract, recovery work, acceptance infrastructure or the remaining verification.

Legend for the last three columns of the detailed sections below:

- **Gate** — what the missing input gates (`None` means implementation continues regardless).
- **Release?** — does it block the complete approved product (all approved launch behaviour usable).
- **Deploy only?** — does it block production deployment/paid operation while a safe limited release remains possible.

## 1. Free trial and free video economics — PD-02, PD-11, PD-62, PD-63, PD-64, PD-66, PD-88

| | |
|---|---|
| **Question** | What starter credit amount and which specific model/settings allowlist is authorised for the one free video, and is an approved Vivid spend budget available for provider grant shortfalls? |
| **Recommendation** | Keep production free-video admission **disabled** until one measured model/settings combination plus retry overhead is costed, then grant exactly that measured amount (rounded up per PD-53) as one 30-day starter grant. |
| **Reason** | PD-63 and PD-88 forbid inferring the grant from advertised provider pricing; retries and processing overhead change the true cost. |
| **Implementation affected** | `backend/app/services/entitlements` starter-grant configuration, generation admission gate, free-model allowlist, `/models` filtering. |
| **Gate** | Free video and starter grants remain fail-closed. |
| **Release?** | Yes — the approved free trial cannot be exercised. |
| **Deploy only?** | Also yes; paid-only deployment is possible if free trial is explicitly launched disabled. |

## 2. AI Director entitlement model and paid plan — PD-03, PD-65, PD-86, PD-87

| | |
|---|---|
| **Question** | Which Director model/provider is the single supported one, what is its measured per-plan token cost, and what credit price applies to a paid rerun? |
| **Recommendation** | One explicitly configured model with a bounded token budget per plan; one free plan per account (not per project) consumed only on delivered-and-saved plans; paid reruns fail closed until the price exists. |
| **Reason** | PD-65 and PD-86/87 already settle grant and consumption semantics; only the model and measured cost are missing. |
| **Implementation affected** | Planning job model selection, entitlement consumption path, Director rerun quote, `GenerationQuote`/entitlement projections. |
| **Gate** | Paid Director reruns; free-plan admission stays disabled without a measured budget. |
| **Release?** | Yes — the approved Director entitlement cannot be granted. |
| **Deploy only?** | No — implementation is otherwise complete. |

## 3. Production quote catalogue, margin and exposure limits — PD-06–PD-10, PD-51–PD-53, PD-69, PD-70, PD-89

| | |
|---|---|
| **Question** | What are the published per-scene price entries (model × duration × resolution), the target margin, the per-generation and per-account daily provider-cost exposure limits, and the single operations reset timezone? (UTC recommended.) |
| **Recommendation** | Publish one immutable price-list version from measured provider costs, set conservative exposure limits for the first release, and use UTC as the sole exposure-reset timezone until an operator calendar exists. |
| **Reason** | PD-08 makes the approved quote a hard charge ceiling, so underestimating creates direct loss; PD-70 requires an explicit reset rule that must be identical in code and monitoring. |
| **Implementation affected** | `backend/app/services/generation/pricing.py`, `ProductionQuote`/budget reservation, `ProductionBudgetService`, exposure counters, quote snapshot models. |
| **Gate** | Paid production start/resume/regenerate and paid exports stay fail-closed (quote gate tests already prove no reservation happens without a quote). |
| **Release?** | Yes — approved paid production is not usable. |
| **Deploy only?** | No — free/limited flows remain available. |

## 4. Credit packs, currency, Polar product mapping, refund mapping — PD-01, PD-12, PD-67, PD-68

| | |
|---|---|
| **Question** | Exact quantities and prices of the three one-time packs, launch currency, Polar product identifiers for each pack, and the refund-to-pack mapping. |
| **Recommendation** | Three versioned one-time product mappings (no subscriptions), one launch currency stated on every quote and receipt, refunds mapped by the original pack identifier. |
| **Reason** | PD-01/PD-12 settle the shape; identifiers must be provisioned, never guessed. |
| **Implementation affected** | Checkout creation, signed webhook reconciliation, credit ledger pack provenance, `/credits` purchase UI, customer portal. |
| **Gate** | Live checkout, purchase, and invoicing are unavailable; signed-event reconciliation replay protection already exists. |
| **Release?** | Yes — approved top-up flow cannot complete. |
| **Deploy only?** | Yes — deployment without purchase is possible but is not the approved product. |

## 5. Account storage quota value — PD-18, PD-71, PD-74, PD-75, PD-76

| | |
|---|---|
| **Question** | The numeric account-wide byte quota (covering active and archived persistent files) and its presentation threshold values. |
| **Recommendation** | One configurable account-wide byte limit; keep the settled 30-day trash window and the 80/95/100% warning thresholds; never auto-delete. |
| **Reason** | PD-71/PD-74 settle scope and PD-76 forbids deleting user work; only the number and egress-cost basis are missing. |
| **Implementation affected** | `app/services/storage/usage.py`, upload admission, `/uploads/storage-usage` (`account_quota_bytes` currently reported as unconfigured), and the storage screen. |
| **Gate** | Quota enforcement remains advisory ("usage shown, no limit claimed"). |
| **Release?** | Yes — approved quota enforcement is not active. |
| **Deploy only?** | No — usage reporting and the trash lifecycle are already live. |

## 6. Export and premium-asset pricing/licensing — PD-15, PD-16, PD-72, PD-73, PD-79, PD-80, PD-81, PD-82, PD-84, PD-85

| | |
|---|---|
| **Question** | Measured full-quality export price, premium kit/template credit prices, and the actual licence grants for each premium asset (account-wide vs single use); plus the failed-preview retry bound required by PD-79. |
| **Recommendation** | Fail closed on every paid export/premium asset until an explicit catalogue entry exists; publish licence text with each premium entry; cap failed preview attempts per project at one (matching the one successful preview entitlement). |
| **Reason** | PD-79 requires a concrete failed-preview retry rule, and PD-84 forbids implying account-wide use where the licence does not allow it. |
| **Implementation affected** | `app/services/export/service.py` pricing gate, `app/services/asset_library/catalog.py`, preview admission in `app/jobs/preview.py`, editor export UI. |
| **Gate** | Paid export and premium asset unlocks stay refused with a clear message. |
| **Release?** | Yes — approved paid export is unusable. |
| **Deploy only?** | No — free preview and basic export paths remain testable. |

## 7. Archive, ownership transfer and workspace defaults — PD-14, PD-56, PD-77, PD-78

| | |
|---|---|
| **Question** | (a) Exact archive/unarchive UI behaviour and label for the one-active-project rule; (b) whether workspace default settings, archive retention and ownership transfer are in launch scope at all; (c) the operations timezone/holiday calendar for PD-56 deadlines. |
| **Recommendation** | (a) Unarchive blocked while another project is active, with an explicit "archive or delete another project first" message and no auto-archive; (b) keep ownership transfer and workspace defaults out of launch (they have no backend contract) and hide the corresponding Stitch states as already excluded; (c) UTC + Mon–Fri until a holiday calendar is maintained. |
| **Reason** | PD-77/PD-78 already fix the rule; the missing piece is the product wording/scope confirmation and the calendar data. |
| **Implementation affected** | Project archive endpoints/UI, settlement deadline calculation (`docs`/`production_settlement`), settings screens. |
| **Gate** | Archive UI strings, settlement business-day deadlines. |
| **Release?** | Architecturally yes for archive; ownership transfer is already an approved exclusion. |
| **Deploy only?** | No. |

## 8. Operational notifications and retention — PD-56, PD-57, PD-59, PD-61, PD-97, PD-107, PD-108

| | |
|---|---|
| **Question** | Alert recipients and channels for review/escalation breach, the legal minimum finance-record retention period, and the approved legal position on purchased-credit expiry. |
| **Recommendation** | Capture-only notification delivery for acceptance (persisted in-app notifications already exist), finance retention aligned to the accounting period required by the launch jurisdiction, purchased credits non-expiring unless legal review says otherwise. |
| **Reason** | Delivery configuration and legal retention are operator/legal authority; engineering can persist and retry without inventing recipients or periods. |
| **Implementation affected** | Notification delivery adapter, admin alert routing, retention/anonymisation job, credit expiry policy in the ledger. |
| **Gate** | Outbound alerting and any income-record deletion; none of it blocks customer flows. |
| **Release?** | No — no approved customer journey depends on alert delivery. |
| **Deploy only?** | Yes (operational readiness). |

## 9. Invoicing and tax presentation — PD-68, PD-61

| | |
|---|---|
| **Question** | Does launch require customer invoicing (VAT/tax invoice documents) in addition to Polar receipts, and which fields must appear? |
| **Recommendation** | Launch with Polar-issued receipts only; treat formal invoicing as a post-launch feature unless the launch jurisdictions require otherwise. |
| **Reason** | No invoicing contract exists in the product; inventing invoice fields would create legal exposure. |
| **Implementation affected** | Customer portal, credits purchase confirmation, account settings. |
| **Gate** | Invoicing documents only. |
| **Release?** | No, if receipts suffice for launch jurisdictions. |
| **Deploy only?** | Yes. |

## Safe-limited-release position

With items 1–6 unresolved, Vivid can be released **only** as a limited product: unauthenticated marketing, authentication, project creation with saved Director plans (free-plan admission disabled), editor and preview work, media library with the 30-day trash lifecycle, Shorts, Dubbing, generation history/playback where a paid provider path is already configured and quoted, and admin review tooling — **with paid production, paid export, premium assets, credit top-up, and the free trial all fail-closed**.

The complete approved product requires items 1–6. Production deployment additionally requires items 7–9 plus the executed PC acceptance run.

## What engineering will not do without these inputs

- Invent prices, pack sizes, currencies, Polar product identifiers, quota bytes, exposure thresholds, model/provider selections, licence terms, alert recipients, or legal retention periods.
- Enable a paid generation, export, purchase, or free grant to make a screen look complete.
- Remove mandatory UI states; gated actions stay visible with an explicit "not yet available" explanation.
