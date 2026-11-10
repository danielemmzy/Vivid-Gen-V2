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

## SES sandbox verification (2026-11-10)

- A single controlled SES v2 send in `us-east-1` using the backend-configured
  credential source was accepted by SES and returned a provider message ID.
  This proves API acceptance only; inbox delivery was not independently
  confirmed here.
- The frontend signup route was exercised on `http://localhost:3001` with the
  already configured verified Gmail identity. Account creation returned 200 and
  `emailVerified=false`, but the frontend SES callback returned HTTP 403. The
  frontend AWS identity is different from the backend identity that accepted
  the controlled send. No verification link was therefore available for a
  browser completion test.
- Frontend server logs recorded only the recipient domain and provider status;
  no token, credential, or email body was logged. Better Auth did not mark the
  account verified when delivery failed.
- The frontend `.env.local` contains region/sender/credential entries but does
  not declare `EMAIL_PROVIDER`; without an explicit `EMAIL_PROVIDER=ses`, the
  implementation defaults to capture. Do not enable SES until the frontend
  credential belongs to the intended SES account and has `ses:SendEmail` for
  the verified sender.
- SES sandbox restrictions remain in force: only verified identities may
  receive mail. Production access was not requested or bypassed.

## Dedicated sender verification (2026-11-10)

- Frontend server configuration now includes `EMAIL_PROVIDER=ses`,
  `SES_REGION=us-east-1`, and the existing verified sender. The frontend AWS
  identity resolves to IAM user `vivid-gen-ses-sender` in account
  `653865282177`; no key material is recorded here.
- `sesv2 get-email-identity` reported the configured sender as verified for
  sending.
- One controlled message to `njokudanny234@gmail.com` was accepted by SES in
  `us-east-1`. Provider message ID:
  `010001a1c41ebded-9a16912c-1ad5-4052-a11c-2bfd02a2725a-000000`.
- The same sandbox recipient already had an account, so a new signup returned
  the expected duplicate-account response (`422`). A verification resend then
  returned `200`, and the server log recorded `email_accepted` for the
  verification message. A password-reset request returned `200`, and the log
  recorded `email_accepted` for the reset message.
- Inbox receipt and clicking either link were not observable in this runtime;
  therefore verification completion, password change, old-password rejection,
  and token replay were not claimed as live browser results. The deterministic
  local suite covers those behaviors.
