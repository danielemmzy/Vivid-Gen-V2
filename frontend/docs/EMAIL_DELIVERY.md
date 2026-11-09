# Vivid Gen email delivery

Verification mail is sent through the transport in
`src/lib/email/transport.ts`. Better Auth owns token generation, persistence,
expiry and verification state; the V2 integration sets verification tokens to
expire after one hour and enables delivery after sign-up. Better Auth's replay
behavior is intentionally idempotent: a consumed link cannot change the
account again and the verification callback runs only once.

Password-reset mail uses the same transport and safe logging rules. Better
Auth stores reset tokens in the existing `verification` table, expires them
after one hour, deletes them after a successful reset, and revokes existing
sessions when the password changes.

## Local development

Use:

```text
EMAIL_PROVIDER=capture
```

The capture transport does not contact AWS and logs only a structured event
with the email kind and recipient domain. It never logs the verification URL,
token, subject or body.

## Production

Production must use SES:

```text
EMAIL_PROVIDER=ses
SES_REGION=<AWS region, for example eu-west-1>
SES_FROM_EMAIL=<verified SES sender identity>
SES_CONFIGURATION_SET=<optional SES configuration set>
```

The application fails closed at startup if production is configured with the
capture provider or if the SES region/sender is missing. AWS credentials are
provided by the runtime's IAM role or secret manager and are not application
environment values in this repository.

The runtime identity should have only the SES permission required by this
adapter: `ses:SendEmail` on the intended SES identity/resource in the selected
region. Keep SES sandbox restrictions, sender verification, DNS
authentication (DKIM/SPF/DMARC), bounce/complaint handling, and production
quota approval as deployment checks.

Provider failures are represented as safe `EmailDeliveryError` values. SES
throttling, timeouts, and 5xx failures are retried at most three times with
bounded exponential backoff; permanent 4xx/rejection failures are not retried.
The structured events distinguish send requested, SES accepted, and failed;
SES acceptance is not treated as confirmed inbox delivery. Automated tests use
fake transports and never send real email. Node's built-in coverage run reports
92.31% line coverage for the new transport module.
