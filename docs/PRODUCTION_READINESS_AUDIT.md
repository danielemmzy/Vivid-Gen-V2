# Vivid Gen V2 production-readiness audit

**Audit date:** 2026-11-10  
**Repository:** `danielemmzy/Vivid-Gen-V2`  
**Commit reviewed:** `e49a3f5` (`main`)  
**Scope:** evidence and launch planning only; no application behavior, database, provider, AWS, billing, or deployment changes were made.

## Executive assessment

Vivid Gen V2 is locally testable and has a substantial FastAPI/Next.js product implementation, but it is **not production-ready**. The strongest evidence is the local authentication, backend, and frontend test coverage. The decisive launch blockers are external or operational: no selected production hosting topology/domain, no hosted database/Redis/worker deployment evidence, no live SES verification, no hosted Fal callback/reconciliation evidence, no verified Polar production configuration, no tested production backup restore, and no owned alerting/incident process.

The existing `backend/docker-compose.yml` is a local development/staging stack: it publishes PostgreSQL and Redis ports and uses named local volumes. It is not evidence of a hardened production deployment. No `.github/workflows` directory or production deployment manifest was found.

## Baseline evidence

- Git remote: `https://github.com/danielemmzy/Vivid-Gen-V2.git`.
- Branch/commit: `main` / `e49a3f5`.
- Working tree: no tracked modifications. Preserved untracked `.venv`, `.tools`, archives, backup dump, reverse-engineering files, and third-party assets were not changed.
- Backend: `40 passed, 4 skipped` with `pytest -q -rs`. The four skips are the recovered integration tests requiring `TEST_DATABASE_URL`; they were not run against the development database in this audit.
- Frontend: `npm run test:email` passes 23 tests; `npm run typecheck` passes; `npm run lint` exits 0 with six existing warnings; the production-configured build passes and generates 46 routes.
- Local migration evidence already recorded: Alembic head `0014`, Prisma auth migration up to date. Hosted migration state is unknown.
- Authentication Tickets #1–#5 remain open and labeled `ready-for-human`.

## Production scorecard

Statuses use the required meanings: VERIFIED, IMPLEMENTED_NOT_EXTERNALLY_VERIFIED, PARTIALLY_IMPLEMENTED, NOT_IMPLEMENTED, BLOCKED_BY_HUMAN, NOT_APPLICABLE.

| Workstream / requirement | Status | Evidence | Missing work / acceptance |
|---|---|---|---|
| Better Auth secret, password recovery, verification handlers | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | `frontend/src/lib/auth.ts`; auth suite 23 passed | Run against selected HTTPS deployment; verify SES delivery and privacy logs. |
| Trusted origins, CSRF/origin checks, secure cookies | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | Server-only URL/trusted origins and production HTTPS validation; handler origin tests | Production domain, TLS proxy, forwarded headers, cookie attributes and browser checks. |
| Backend verified-email enforcement | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | `require_verified_email`; protected generation/upload/workflow/project/production routers | Run against deployed auth/core database and verify every private route policy. |
| Internal Next.js to FastAPI authentication | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | HMAC user/role/timestamp headers and backend verifier | Secret storage/rotation, proxy networking, replay/rate-limit tests in staging. |
| Project/resource ownership and RLS | PARTIALLY_IMPLEMENTED | Owner-scoped services; `tests/integration/test_ownership_boundaries.py` proves cross-user denial for brand kits, project rename, project assets, exports, media presigns, and generation read/rename against real PostgreSQL (5 passed) | Disposable two-user coverage ran as the `postgres` superuser, which bypasses RLS — it proves the application layer, not the policies. Re-run as the non-superuser app role in hosted staging. |
| SES email production delivery | BLOCKED_BY_HUMAN | Capture/SES adapter and mocked failure tests | Select region/domain, identity/DKIM, SPF/DMARC, IAM, sandbox/production access, bounces and quota. |
| Fal new-job routing and callbacks | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | Fal provider, signed webhook tests and recovery tests | Hosted key/model access, public HTTPS callback, live signature/replay/dedupe and cost reconciliation. |
| Modal legacy compatibility | PARTIALLY_IMPLEMENTED | Modal callback/client and historical metadata paths | Deployable worker source/signing behavior unavailable; keep Modal disabled for new jobs. |
| Generation state/retry/approval specification | PARTIALLY_IMPLEMENTED | Existing generation service/retry and approved Fal plan | Verify pinned versions, two retries, paused replacement approval, expiry and state invariants. |
| Credit reservation/settlement/refund | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | Credit service and recovered race tests | Run duplicate callback/cancel/provider-failure cases against disposable DB; reconcile real provider costs. |
| Polar checkout and credit purchases | PARTIALLY_IMPLEMENTED | Polar plugin/webhook route; product IDs empty in backend example | Configure products, currency, tax/refund decisions, credentials and reconciliation. Keep paid flow disabled. |
| S3 private media and signed URLs | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | Presign/ownership code, short TTL, narrow delete prefixes | Confirm hosted IAM/lifecycle, content validation, cross-user denial and expiry in staging. |
| Upload/output cleanup and retention | PARTIALLY_IMPLEMENTED | Cleanup job and storage runbook | Approve retention/deletion policy; exact delete permission or lifecycle rule; test restore/delete. |
| PostgreSQL/Alembic and Prisma migration ownership | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | Local Alembic 0014 and Prisma status documented | Identify hosted target, backup, staging copy, apply/verify only pending migrations. |
| Database roles/RLS production posture | PARTIALLY_IMPLEMENTED | Core RLS and system context exist | Verify non-superuser app role, grants, RLS policies and auth schema access in hosted staging. |
| Redis/ARQ worker/scheduler recovery | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | Compose services, leases/reconciliation code, recovered worker test | Deploy independent API/worker/scheduler with private Redis and restart drills. |
| Observability and alerting | PARTIALLY_IMPLEMENTED | Prometheus metrics, health/readiness, Sentry hooks, runbook | Select owner; dashboards, thresholds, notification routes and alert drills. |
| Backups and restore | PARTIALLY_IMPLEMENTED | Operations runbook and local dump artifact | Choose hosted backup target/RPO/RTO and execute isolated restore including media metadata. |
| Account export | IMPLEMENTED_NOT_EXTERNALLY_VERIFIED | Account export API/frontend and focused tests | Verify production authorization, sensitive-field policy and support workflow. |
| Account deletion/retention | BLOCKED_BY_HUMAN | Explicitly disabled in runbook and roadmap | Approve legal/retention/refund/active-job/media policy before implementation. |
| Privacy, terms, refunds, acceptable use, AI disclosure | BLOCKED_BY_HUMAN | Landing copy is not a complete legal policy | Legal/business owner supplies reviewed documents and support contact. |
| CI/CD, dependency/security scanning, release rollback | NOT_IMPLEMENTED | No GitHub workflow or production deployment manifest found | Add reviewed CI/staging promotion, scans, migration gate and rollback drill. |
| Browser/mobile/accessibility acceptance | PARTIALLY_IMPLEMENTED | Frontend lint/typecheck/build; browser automation unavailable | Run localhost and deployed browser checks, keyboard/contrast/reduced-motion/mobile matrix. |

## Confirmed launch blockers

1. No selected production domain, TLS/reverse-proxy topology, frontend/backend hosting, private service networking, or deployment ownership.
2. SES is not live-verified; capture tests are not delivery evidence.
3. Fal callbacks, provider pricing/model access, and reconciliation are not verified against the intended hosted account.
4. Polar production products, legal entity, currency/tax/refund decisions and reconciliation approval are absent. Paid generation must remain disabled.
5. Hosted PostgreSQL/Redis roles, migrations, backups, restore target, RPO/RTO, and media lifecycle are unknown.
6. Monitoring, alert routing, on-call ownership, and incident drills are not established.
7. Account deletion and data-retention rules require human/legal approval.
8. The deployable Modal worker source/signing behavior is unavailable; Modal must remain legacy-only and disabled for new submissions.

## Human decisions and external inputs

- Choose production hosting and HTTPS domain; provide proxy forwarding and DNS ownership details.
- Choose AWS SES region/sender domain, sandbox versus production sending, quota, bounce/complaint owner, and least-privilege IAM role.
- Provide Fal production account/model approvals, callback domain, price source, commercial-use review, and reconciliation owner.
- Decide Polar production launch, products/prices/currency, tax, refund and chargeback policy, and legal entity.
- Choose hosted PostgreSQL/Redis, backup destination, retention, RPO/RTO, and restore owner.
- Approve account deletion, media retention, legal holds, active-job treatment, and support/privacy policy.
- Name alert/on-call owners and approve initial SLO targets.

## Proposed initial SLO targets (not current guarantees)

- API availability: 99.5% monthly for authenticated API routes.
- Readiness: alert after 3 consecutive failed checks over 5 minutes.
- Queue age: page when oldest queued job exceeds 10 minutes; warn at 5 minutes.
- Worker heartbeat: page after 5 minutes without a healthy heartbeat.
- Fal failures: warn above 5% over 15 minutes; page above 15% or on provider outage.
- Webhook failures/replay spikes: page on 5 consecutive signature failures or 10-minute callback lag.
- Credit drift: page on any unexplained non-zero reconciliation delta.
- SES: warn on any bounce/complaint spike and page on repeated provider failures.
- Storage growth: warn when weekly growth exceeds approved budget or cleanup backlog is older than 24 hours.

These values require owner approval before becoming alerts.

## Incident-response minimum

1. Confirm impact and incident owner; preserve request IDs, provider IDs and safe error codes without collecting secrets, prompts or signed URLs.
2. If money or duplicate jobs are suspected, set the existing generation kill switch off and stop checkout before changing data.
3. Check API/readiness, Redis/worker heartbeats, webhook lag, provider health, ledger reconciliation, storage growth and recent deploys.
4. Preserve evidence, communicate user impact, and avoid ad-hoc refunds/deletes.
5. Recover using the documented forward/restore procedure in an isolated target, verify invariants, then resume traffic gradually.
6. Record timeline, root cause, customer impact, credits/media affected, and follow-up work.

## Recommended implementation order

1. Select hosting/domain/owners and create staging with private PostgreSQL, Redis, S3 and independent API/worker/scheduler services.
2. Complete P0 state/credit/provider/reconciliation work from the existing Fal plan; keep new work Fal-only and paid actions fail-closed.
3. Complete disposable two-user ownership/RLS and media lifecycle tests.
4. Configure SES/Fal/Polar in sandbox or staging and run signed callback, delivery, refund and reconciliation drills.
5. Add CI/CD, security scanning, migration gates, dashboards, alerts and a tested database/media restore.
6. Run browser/mobile/accessibility acceptance, legal/support review, then stage a controlled production release with rollback ready.

## Acceptance rule

Do not mark a row VERIFIED from code inspection or local tests where it requires hosted infrastructure, provider delivery, payment, DNS/TLS, or restore evidence. Keep checkout and paid generation disabled until every P0 financial, security, callback, ownership, backup and monitoring gate has evidence.

