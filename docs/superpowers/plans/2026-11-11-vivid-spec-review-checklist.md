# Vivid Gen V2 — Specification and Ticket Review Checklist

Status: **Specification approved; ticket plan awaiting review**

This checklist records gates for the document package. It does not authorize code, database, provider, ticket-tracker or deployment changes.

## Specification fidelity

- [ ] D1–D52 appear exactly once in the traceability table, with unavailable mappings marked `mapping unavailable` rather than guessed.
- [ ] Every D1–D52 ticket reference matches the actual T01–T14 heading; no round/question mapping is asserted without a source.
- [ ] D34 revised wording is active: incomplete-evidence compatible models remain discoverable with evidence-status labels; paid submission remains gated.
- [ ] D34-original is recorded separately as superseded.
- [ ] Fal is the only active live provider; Modal-hosted Wan is legacy-only; Fal-hosted Wan is evaluated by the same evidence gates and is not disabled by name alone; MuAPI is fully deferred.
- [ ] Clipping/shorts precedes audio/music, which precedes multi-image editing.
- [ ] Multi-image starts at a maximum of three validated references.
- [ ] Upload-only clipping is explicit; URL/YouTube import requires a later security/licensing review.
- [ ] Owned completed outputs are reusable without regeneration charges while retained.
- [ ] Exact endpoint/version/settings/quote are pinned; every integer reservation increase requires renewed approval.
- [ ] Unknown cancellation/provider outcomes hold reservations; cancellation request alone never refunds.
- [ ] T05/T06 prohibit automatic provider/model fallback across API, worker and webhook paths; replacements require approval and a fresh quote.
- [ ] T05/T06 hold reservations for uncertain cancellation/completion outcomes and settle only through idempotent confirmed-outcome paths.
- [ ] Human decisions are explicit for retention/legal periods, alert owners/thresholds/SLOs, rights approval and any paid benchmark.
- [ ] T01 defines the version-controlled model-evidence artifact and required fields without fabricating evidence.

## Repository-grounded current behavior

| Area | Evidence currently present | Gap or uncertainty | Planned ticket |
|---|---|---|---|
| Provider/catalog | Fal catalog, registry and model router exist; Modal/Wan references remain | Active-vs-legacy boundary is not yet enforced | T01,T02 |
| Generation | `GenerationService`, ARQ and callback seams exist | Cancellation and fallback behavior conflict with target policy | T05,T06 |
| Fake provider | Fixture-backed delayed success exists | Required deterministic failure/callback scenarios absent | T03 |
| Uploads | Content-type allowlist and scoped presign exist | Direct PUT does not prove magic-byte/size validation | T01,T08 |
| Storage cleanup | Webhook-record cleanup exists | Orphan S3 discovery/permission evidence incomplete | T09 |
| Credits | Ledger/reservation services and recovered integration tests exist | Full unknown/overage exactly-once proof incomplete | T03,T05,T06 |
| Account deletion | Account routes/export patterns exist | Active-job deletion, cleanup and callback race not verified | T09,T13 |
| Frontend | Forms, projects, status and auth pages exist | Unified quote/replacement/result UX and accessibility require verification | T04,T07,T13,T14 |
| Operations | Compose, Alembic and cleanup commands exist | Alert thresholds/owners and verified restore are not evidence | T10 |

Evidence labels in this checklist mean:

- **Verified in repository** — source/configuration exists at the cited path.
- **Verified by executed test** — a command was actually run and its result recorded; none were run during this review.
- **Documented proposal — not implemented** — a ticket requirement or proposed future test/tool.
- **Not verified** — the repository does not establish the claim.
- **Blocked pending human decision** — policy, legal, ownership, rights, or budget input is required.

Current status: source/configuration observations above are **Verified in repository**; all ticket behavior is **Documented proposal — not implemented** unless a future execution report records a test; hosted provider behavior, production pricing, rights approval, backup/restore and alert activation are **Not verified**; retention/legal periods, alert owners/thresholds, model-rights approval and paid benchmark budget are **Blocked pending human decision**.

## Required approvals before execution

- [ ] Approve architecture and 14-ticket order.
- [ ] Approve the no-cost fake image-to-video PoC.
- [ ] Approve Fal-only active provider and Modal legacy quarantine.
- [ ] Approve retention durations, legal exceptions and deletion policy.
- [ ] Approve alert owners, thresholds, escalation and SLOs.
- [ ] Approve commercial-use evidence per enabled model.
- [ ] Approve any paid Fal benchmark separately with budget and stop conditions.

## Ticket quality checks

- [ ] Every ticket has stable ID, scope, prerequisites, non-goals, objective acceptance criteria, exact repository-supported tests or explicitly named tests it must create, rollback/evidence and traceability.
- [ ] T01 remains investigative; urgent security remediation is split if needed.
- [ ] T03 remains bounded and fake/non-billable, not a production rewrite.
- [ ] T05/T06 enforce pinning, reapproval, unknown outcomes and no automatic replacement.
- [ ] T05 proposed tests cover pinned retries, silent-substitution rejection, explicit replacement approval, and one-credit increases.
- [ ] T06 proposed tests cover successful/uncertain cancellation, completion after cancellation request, duplicate/late callbacks, and exactly-once settlement.
- [ ] T08 is upload-only and validates real media before processing.
- [ ] T09 does not invent legal retention or broaden AWS permissions.
- [ ] T11 precedes T12; T11 does not depend on the entire T10 operations ticket; T13 does not unnecessarily depend on T09; no dependency cycle blocks useful work.
- [ ] T14 adds browser coverage and does not substitute for ticket-level tests.
- [ ] No ticket requires MuAPI, paid Fal, a second queue/ledger/database, or destructive migration.

## Exact repository-grounded verification commands

These commands are proposed for execution tickets, not run during this document-only correction:

```powershell
# Backend isolated integration stack (never point at development data)
docker compose -f backend/docker-compose.test.yml up -d
cd backend
$env:DATABASE_URL='postgresql+asyncpg://postgres:postgres@localhost:55432/vividgen_test'
alembic upgrade head
$env:TEST_DATABASE_URL='postgresql+asyncpg://postgres:postgres@localhost:55432/vividgen_test'
$env:REDIS_URL='redis://localhost:56379/0'
pytest tests/integration -m integration -v

# Frontend package scripts
cd ..\frontend
npm run test:email
npm run test:unit
npm run typecheck
npm run lint
npm run build
npm run test:e2e
```

Before running any command, verify the current `.env` and service target; do not print secrets. Stop only containers/processes started for the ticket. `backend/docker-compose.test.yml` uses ephemeral Postgres 55432 and Redis 56379 and is separate from development services.

## Production-readiness evidence matrix

| Gate | Verified now | Required evidence | Status |
|---|---|---|---|
| Security/ownership | Some owner checks and private storage seams | Negative cross-owner tests, deletion race tests | Open |
| Jobs/workers | ARQ/Postgres/Fal seams | Recovery, cancellation and unknown-state tests | Open |
| Billing/ledger | Reservation/ledger code and recovered tests | Concurrent all-path exactly-once plus overage reconciliation | Open |
| Provider callbacks | Fal verification/idempotency code | Hosted replay/latency and legacy reconciliation evidence | Open |
| Upload/storage | Scoped presigns/signed downloads | Magic-byte validation and orphan cleanup evidence | Open |
| Migrations | Existing Alembic/Prisma histories | Target-specific hosted history/restore | Open |
| Frontend UX | Existing forms/pages | Local browser journey, responsive/a11y/reduced-motion checks | Open |
| Operations | Compose/cleanup/runbook seams | Owned alerts, backup creation and verified restore | Open |
| Deployment | Local configuration documented | Production secrets/domain/provider permissions and rollback | Open |

## Separate approval/publication statuses

- **Specification ready for user approval:** Yes — approved by the user as the design baseline.
- **Ticket plan ready for publication:** No — verification paths and dependency corrections must be reviewed; no tracker publication is authorized.
- **User approval received:** Yes, for the specification only. Ticket publication, PoC execution, implementation, paid benchmarks, and deployment remain unauthorized.

## Review outcome

The specification is approved as a design baseline, but the ticket plan remains subject to separate review. Tickets are **not ready for publication** because no issue-tracker connection is configured and execution has not been authorized. Unverified claims, production thresholds, legal retention and provider evidence remain explicit production blockers. No commands were executed during this document-only pass. No code, tests, schemas, databases, provider settings, paid calls, commits, deployments or tickets were changed/created by this document-only pass.
