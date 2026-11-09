# Better Auth configuration and security audit

**Ticket:** GitHub #1 — Better Auth configuration and security audit
**Scope:** Audit only. No application or database changes were made for this ticket.
**Checkout:** `Vivid-Gen-V2`
**Audit date:** 2026-11-09

## Conclusion

The V2 checkout has a working Better Auth/Prisma integration and a server-only
`BETTER_AUTH_SECRET`, but the authentication foundation is not ready to advance
to production email flows without the follow-on tickets. Email/password is
enabled and the UI exposes sign-in/sign-up/email-verification/forgot-password/
reset-password views through the installed Better Auth UI package. The server
does not configure an email delivery callback, so verification and reset
delivery are not operational. The backend also receives a signed user id and
role, but no email-verification claim; verification gating belongs to the
route/session work in Ticket #4 and was intentionally not implemented here.

No Prisma migration is justified by this audit. The existing auth migration
already contains `emailVerified`, the `verification` table, session/account
tables, indexes, and foreign keys needed by Better Auth.

## Existing and verified

| Area | Evidence | Assessment |
| --- | --- | --- |
| Better Auth server | `frontend/src/lib/auth.ts:21-29` | `betterAuth` uses the Prisma adapter, the server-only `BETTER_AUTH_SECRET`, and enables email/password. |
| Auth route | `frontend/src/app/api/auth/[...all]/route.ts:1-4` | `GET` and `POST` are wired through `toNextJsHandler(auth)`. |
| Auth views | `frontend/src/app/(auth)/auth/[authView]/page.tsx` | The installed UI package supplies sign-in, sign-up, email-verification, forgot-password, and reset-password paths. Views existing does not prove delivery or completion works. |
| Auth schema | `frontend/prisma/schema.prisma:24-98` | User, Session, Account, and Verification models are present in the `auth` schema. `User.emailVerified` defaults to false. |
| Auth migration | `frontend/prisma/migrations/20260904154554_init_auth/migration.sql:1-83` | The schema, tables, indexes, cascades, and verification storage are defined. No additional schema is required for this audit. |
| Secret validation | `frontend/src/env.js:9-18,36-47` | `BETTER_AUTH_SECRET` is server-only and requires at least 32 characters; it is not exposed through `NEXT_PUBLIC_*`. |
| Backend request trust | `backend/app/dependencies.py:23-35,37-51` and `backend/app/core/security.py` | FastAPI validates an HMAC-signed internal principal and applies rate limiting/role checks. This is separate from Better Auth session verification. |

## Gaps and follow-on work

1. **Email verification delivery is not configured.** `frontend/src/lib/auth.ts`
   does not define Better Auth's `emailVerification.sendVerificationEmail` or
   `sendOnSignUp`/`sendOnSignIn`. A provider, sender identity, URL/origin, and
   development delivery strategy must be selected in Ticket #2.
2. **Password reset delivery is not configured.** The UI route exists, but no
   `sendResetPassword` callback is configured. This is intentionally deferred to
   Ticket #3 after the email foundation.
3. **Verification enforcement is not demonstrated.** The backend signed
   principal contains user id/role only. It does not carry or independently
   check `auth.user.emailVerified`; route/session enforcement belongs to Ticket
   #4. Do not infer that the presence of `emailVerified` in Prisma blocks API
   access today.
4. **Origin/cookie/rate-limit choices are implicit.** The installed Better Auth
   version (1.4.9) supports explicit `trustedOrigins`, `rateLimit`, session
   expiry/refresh, `advanced.useSecureCookies`, and CSRF/origin controls, but
   `frontend/src/lib/auth.ts` does not set them. Production values must be
   chosen and tested in the route/session ticket; the audit does not guess
   deployment domains or alter defaults.
5. **Environment documentation is incomplete for auth delivery.**
   `frontend/.env.example:9-26` has the auth secret placeholder but no
   production origin or mail-provider settings. It also documents
   `BACKEND_API_URL=http://localhost:8000`, while the V2 local backend used for
   verification is port 8001. This is a documentation/configuration follow-up,
   not a reason to change the auth schema in Ticket #1.
6. **Frontend auth tests are absent.** There are no project-owned tests covering
   sign-up, verification, reset, cookie/session behavior, or origin rejection.
   Ticket #5 should add those tests after Tickets #2–#4 establish the behavior.

## Session and cookie observations

The installed Better Auth declarations document a default seven-day session
expiry and one-day refresh age. Secure cookies are an explicit advanced option
and default to false in the library declaration; the V2 configuration does not
override that setting. This is a production hardening gap, not a migration
gap. The eventual production configuration must set the deployment's trusted
origins and secure-cookie policy deliberately, then verify HTTPS behavior.

## Verification performed

- `frontend`: `npx tsc --noEmit --pretty false` — **passed**.
- `frontend`: `npm run lint` — **passed with existing warnings** (three
  `no-img-element` warnings and two `react-hooks/exhaustive-deps` warnings in
  unrelated existing components/hooks).
- `frontend`: `npm run build` — **passed** (exit code 0). Next.js compiled in
  96 seconds, lint/type validation completed with the existing warnings listed
  above, all 46 static pages were generated, and route optimization completed.
- `backend`: `.venv\\Scripts\\python.exe -m pytest -q --tb=short` — **37
  passed, 4 skipped, 1 failed**. The failure is
  `tests/test_privilege_escalation_http.py::test_correctly_signed_admin_role_is_allowed_through_the_auth_layer`;
  the traceback ends in `ConnectionRefusedError [WinError 1225]` while opening
  the configured PostgreSQL/Redis-backed request path. This is an unavailable
  local service, not an assertion about Better Auth.
- Runtime endpoint checks were not claimed: ports 3001 and 8001 were not
  listening during the audit. `npx prisma migrate status` could not validate
  the database because the shell did not have `DATABASE_URL` loaded; no
  migration command was run and no database was changed.

## Verification review (2026-11-09)

- The existing `backend/docker-compose.yml` defines the expected V2 services,
  named volumes, and health checks. `docker info` failed before Compose could
  be used: the Docker Desktop Linux engine named pipe was absent, so the daemon
  was not running. No container, volume, or database action was attempted.
- Because the database/Redis services were unavailable, the previous backend
  failure remains classified as infrastructure-only. No new backend result can
  be claimed until Docker Desktop is available and the same test command is
  rerun.
- The frontend build was rerun with a long-running session and completed with
  exit code 0. The build output confirms 46 generated pages and the dynamic
  Better Auth route; no auth-specific build error occurred.
- Ticket #5 added deterministic Better Auth journey coverage in
  `frontend/src/lib/email/auth-security.test.ts`, included in the consolidated
  `npm run test:email` command. It covers invalid/duplicate registration,
  sign-in/session/sign-out lifecycle, malformed cookies, trusted callback
  origins, verification-link origin, and delivery-failure behavior without
  sending real email. The full auth/email suite passes 23 tests.

## Scope and migration decision

Ticket #1 is satisfied as an audit deliverable only when the findings above are
reviewed. No application source, Prisma schema, migration, or database was
modified for this ticket. Issues #2–#5 remain open and were not implemented or
relabelled by this audit.
