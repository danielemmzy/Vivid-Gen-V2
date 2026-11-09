# Authentication end-to-end verification

Ticket #5 uses Better Auth's in-process handler with the existing memory test
adapter and deterministic capture callbacks. This exercises the same endpoint
contracts used by the Next.js route without sending real email or touching the
development database.

## Covered locally

- Invalid and duplicate registration.
- Verification link origin, expiry, replay, and resend throttling.
- Sign-in, session lookup, malformed-cookie rejection, and sign-out revocation.
- Generic forgot-password responses, reset expiry/replay, password policy,
  concurrent reset locking, and session revocation after reset.
- Trusted callback-origin rejection and safe state-changing origin handling.
- Capture/SES transport construction, bounded retries, permanent failures, and
  token-redaction behavior.
- Backend HMAC tamper resistance, role enforcement, RLS isolation, and
  authoritative verified-email enforcement.

The test suite does not send live SES mail, use production credentials, or run
destructive account tests against the local development database. The current
frontend test command is:

```text
npm run test:email
```

## Deployment-only verification

The eventual HTTPS proxy must still be exercised with the selected production
origin to confirm secure cookie attributes, forwarded-origin behavior, and
credentialed browser requests. SES domain/DKIM verification, IAM permissions,
quota/sandbox state, bounce handling, and real delivery remain external gates.
