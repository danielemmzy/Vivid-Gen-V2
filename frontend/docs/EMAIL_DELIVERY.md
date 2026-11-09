# Vivid Gen email delivery

Verification mail is sent through the transport in
`src/lib/email/transport.ts`. Better Auth owns token generation, persistence,
expiry and single-use verification; the V2 integration sets verification
tokens to expire after one hour and enables delivery after sign-up.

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

Provider failures are represented as safe `EmailDeliveryError` values and are
retried at most three times with bounded exponential backoff. Non-retryable
configuration errors are returned immediately. Automated tests use fake
transports and never send real email.
