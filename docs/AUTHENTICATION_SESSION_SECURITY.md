# Authentication and session security (Ticket #4)

## Enforced policy

Better Auth owns sessions and the `auth` schema. A signed internal principal is
still required for backend access. The backend reads `auth."user"."emailVerified"`
for the authenticated subject and fails closed with `EMAIL_VERIFICATION_REQUIRED`
for generation, upload, workflow, project, and production routes. Account,
recovery, verification, and read-only credit actions remain available so an
unverified user can recover access and verify their address.

The authenticated frontend shell shows a verification banner and links to the
verification flow. It does not treat a client-provided claim as proof of
verification; the backend remains authoritative.

## Origin and cookie configuration

`BETTER_AUTH_URL` and `BETTER_AUTH_TRUSTED_ORIGINS` are server-only settings.
Development defaults to the local V2 origin (`http://localhost:3001`). In
production both settings are required, trusted origins must be explicit HTTPS
origins, wildcards are rejected, and Better Auth secure cookies are enabled.
No production domain is selected by this change.

## Verification evidence

- Backend authorization tests cover an authoritative verified record and the
  stable rejection code for an unverified record.
- Full backend suite: `40 passed, 4 skipped`.
- Frontend typecheck: passed.
- Frontend lint: passed with the existing six non-blocking warnings (image
  optimization and polling dependency notices).
- Frontend email/auth suite: `17 passed`.
- Production-configured frontend build using non-secret placeholder origin and
  SES settings: completed successfully and generated 46 routes.

No database migration was required. Hosted origin, TLS, cookie behavior behind
the production proxy, and live email/provider delivery remain deployment-level
verification gates.
