# Vivid Gen V2 production readiness and launch plan

## Executive summary

The current V2 implementation is a strong local baseline, not a launchable production service. This plan turns the audit in [docs/PRODUCTION_READINESS_AUDIT.md](../../PRODUCTION_READINESS_AUDIT.md) into dependency-ordered work. It does not authorize deployment, live email, payment, database mutation, or provider spending.

## Current architecture

- Next.js/Better Auth owns the auth schema and user sessions.
- FastAPI owns product data in PostgreSQL schema core and signs internal frontend-to-backend requests.
- Fal owns durable inference callbacks; Redis/ARQ handles application post-processing; Modal is legacy compatibility only.
- S3 stores private source/output objects; signed URLs are short-lived.
- Local Compose provides PostgreSQL, Redis, API, worker and scheduler. It is not a production topology because database/cache ports are published and no production manifests or CI workflow are present.

## Dependency graph

```text
hosting/domain/owners
  ├─> staging network + secrets + managed PostgreSQL/Redis/S3
  │     ├─> migration/role/RLS verification
  │     ├─> SES/Fal/Polar sandbox verification
  │     └─> browser + callback + restore drills
  └─> CI/CD + image/release controls

P0 state/credits/provider/reconciliation
  └─> paid-generation and checkout release gate

retention/legal/support decisions ─> deletion, refunds, customer communications
monitoring owner + thresholds ─> production operations acceptance
```

## P0 tickets

### P0-A — Choose and provision staging topology

**Dependencies:** human hosting/domain decision.  
**Scope:** frontend, API, worker, scheduler, managed PostgreSQL, private Redis, private S3, HTTPS proxy, secret storage and health checks.  
**Acceptance:** documented staging URL and private network exist; readiness checks pass; only the proxy is public; API/worker/scheduler restart independently; no secret appears in logs.  
**Tests:** image builds, /health/live, /health/ready, migration status, private-network checks and restart drill.

### P0-B — Complete state, approval and credit invariants

**Dependencies:** existing Fal plan P0-01 through P0-06.  
**Scope:** legal state transitions, exact catalog/version and pricing snapshot, atomic reserve/settle/release, two pinned retries, paused replacement approval and 24-hour expiry.  
**Acceptance:** duplicate/out-of-order callbacks, cancellation, provider failure, worker crash and concurrent submissions produce one auditable financial outcome; no model/provider/cost change occurs without approval.  
**Tests:** focused unit tests plus recovered disposable integration tests.

### P0-C — Provider and payment staging verification

**Dependencies:** P0-A, P0-B, provider/payment human configuration.  
**Scope:** Fal signed callbacks and reconciliation; Polar sandbox products, webhooks, duplicate delivery, refund and ledger reconciliation; Modal legacy lookup only.  
**Acceptance:** invalid/stale/duplicate events are rejected or safe no-ops; one purchase grants once; refunds reconcile; production server selection remains fail-closed.  
**Tests:** signed callback fixtures and provider sandbox drills; no production payment.

### P0-D — Ownership, RLS and media privacy

**Dependencies:** P0-A and dedicated test database.  
**Scope:** two-user coverage across projects, generations, assets, brand kits, exports, downloads, uploads, signed URLs and account export.  
**Acceptance:** User A cannot read/write/delete/download User B data by identifier; unauthenticated/cross-user signed URLs fail; app role cannot bypass RLS.  
**Tests:** recovered integration suite plus endpoint contract tests.

### P0-E — Backups, restore and retention decisions

**Dependencies:** hosted database/S3 choice and human retention policy.  
**Scope:** encrypted database/media metadata backup, restore target, retention, account deletion and abandoned-object lifecycle.  
**Acceptance:** restore is exercised into an isolated target with schema/version, ledger invariants and representative metadata verified; no destructive production operation is used as a test.

## P1 tickets

### P1-A — CI/CD and release controls

Add CI for backend tests, isolated integration tests, frontend lint/typecheck/build, dependency/security/secret scans, Docker image builds, migration review and staged promotion. Acceptance is an auditable staging deployment and tested rollback/forward-recovery path.

### P1-B — Monitoring, alerts and incident ownership

Instrument dashboards and approved alerts for API/readiness, database/Redis, queue age, workers, Fal callbacks/failures/cost, SES failures, Polar webhooks, ledger drift, storage growth and security events. Assign an owner and exercise the kill-switch and incident checklist.

### P1-C — Browser, accessibility and customer journey acceptance

Run registration → verification → sign-in → create → progress → result/download on localhost and staging. Verify keyboard, contrast, reduced motion, mobile layouts, safe redirects and truthful progress. Fix only auth-related defects in this workstream; keep unrelated Fal UI work in its existing plan.

### P1-D — Legal/customer policy package

Human/legal owner supplies privacy, terms, acceptable-use, AI disclosure, retention/deletion, refund/cancellation, support and pricing/credit disclosures. Acceptance is reviewed copy linked from the product and matching backend behavior. This is not legal advice.

## P2 tickets

- Catalog quality measurement and reviewed model-change procedure.
- Cost/margin dashboards and provider invoice reconciliation.
- Performance, capacity and chaos drills after baseline SLOs are approved.
- Modal source recovery/removal decision after all historical jobs are closed.

## Exact verification commands

```text
cd backend
..\\.venv\\Scripts\\python.exe -m pytest -q -rs
cd ..\\frontend
npm run test:email
npm run typecheck
npm run lint
$env:EMAIL_PROVIDER='ses'; $env:SES_REGION='eu-west-1'; $env:SES_FROM_EMAIL='no-reply@example.com'; $env:BETTER_AUTH_URL='https://example.com'; $env:BETTER_AUTH_TRUSTED_ORIGINS='https://example.com'; npm run build
```

For integration tests, set TEST_DATABASE_URL to a disposable dedicated database only. Never point it at the developer or production database.

## Deployment sequence

1. Approve policies, owners, domain and hosting; create staging and backups.
2. Build and scan images; deploy database migrations to a staging copy only.
3. Verify readiness, roles/RLS, private storage, workers and scheduler.
4. Configure SES/Fal/Polar sandbox or staging credentials and run drills.
5. Run browser/accessibility, ownership, restore and rollback acceptance.
6. Freeze a release tag; deploy API/worker/scheduler, then frontend; run smoke checks; keep paid actions disabled until the financial gate is signed off.
7. Enable paid generation/checkout only after provider, payment, alerting and reconciliation owners approve the evidence.

## Rollback strategy

- Disable new generation with the existing kill switch and stop checkout first.
- Roll back frontend independently when possible; preserve backend state and provider callback compatibility.
- Prefer forward fixes for applied migrations; restore only to an isolated target before any production recovery decision.
- Reconcile provider events and credit ledger before resuming paid traffic.

## Final launch checklist

- [ ] Production domain/TLS/proxy and secret storage approved.
- [ ] Hosted migration histories and least-privilege roles verified.
- [ ] Fal callbacks, model catalog/prices, retries and reconciliation verified.
- [ ] SES delivery, bounce/complaint handling and sender identity verified.
- [ ] Polar products, webhooks, refunds, tax/legal and reconciliation approved.
- [ ] S3 privacy/lifecycle and database/media restore tested.
- [ ] Monitoring, alert routing, on-call and incident drill completed.
- [ ] Browser/accessibility/customer-policy acceptance completed.
- [ ] Release/rollback evidence reviewed by the owner.
- [ ] Paid generation and checkout remain disabled until every P0 item is signed.

