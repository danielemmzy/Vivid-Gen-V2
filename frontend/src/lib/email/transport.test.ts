import assert from "node:assert/strict";
import test from "node:test";
import type { SendEmailCommand } from "@aws-sdk/client-sesv2";

import {
  createCaptureTransport,
  createEmailTransport,
  createSesTransport,
  EmailDeliveryError,
  isIsolatedTestEmailEnvironment,
  passwordResetEmail,
  sendWithRetry,
  verificationEmail,
  type EmailMessage,
} from "./transport.ts";

const message: EmailMessage = {
  kind: "verification" as const,
  to: "creator@example.com",
  ...verificationEmail("Creator", "https://vivid.test/verify?token=secret-token"),
};

void test("capture transport never logs or sends the verification token", async () => {
  const events: unknown[] = [];
  const transport = createCaptureTransport((event) => events.push(event));

  await transport.send(message);

  assert.deepEqual(events, [
    {
      event: "email_captured",
      provider: "capture",
      kind: "verification",
      recipientDomain: "example.com",
    },
  ]);
  assert.equal(JSON.stringify(events).includes("secret-token"), false);
});

void test("production refuses capture delivery and incomplete SES configuration", () => {
  assert.throws(
    () => createEmailTransport({ environment: "production", provider: "capture" }),
    (error: unknown) => error instanceof EmailDeliveryError && error.code === "EMAIL_CONFIG",
  );
  assert.throws(
    () => createEmailTransport({ environment: "production", provider: "ses" }),
    (error: unknown) => error instanceof EmailDeliveryError && error.code === "EMAIL_CONFIG",
  );
});

const isolatedIdentity = {
  APP_ENV: "test",
  VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED: "true",
  VIVIDGEN_TEST_INSTANCE_ID: "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1",
  VIVIDGEN_EXPECTED_TEST_INSTANCE_ID: "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1",
};

void test("production capture is allowed only with complete isolated-test evidence", async () => {
  assert.equal(isIsolatedTestEmailEnvironment(isolatedIdentity), true);
  for (const mutated of [
    { ...isolatedIdentity, APP_ENV: "production" },
    { ...isolatedIdentity, VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED: "false" },
    { ...isolatedIdentity, VIVIDGEN_TEST_INSTANCE_ID: undefined },
    {
      ...isolatedIdentity,
      VIVIDGEN_TEST_INSTANCE_ID: "9E2EAF0D-6226-4A91-BCD8-E5BD17C4D0F1",
      VIVIDGEN_EXPECTED_TEST_INSTANCE_ID: "9E2EAF0D-6226-4A91-BCD8-E5BD17C4D0F1",
    },
    {
      ...isolatedIdentity,
      VIVIDGEN_TEST_INSTANCE_ID: "not-a-uuid",
      VIVIDGEN_EXPECTED_TEST_INSTANCE_ID: "not-a-uuid",
    },
    { ...isolatedIdentity, VIVIDGEN_EXPECTED_TEST_INSTANCE_ID: "another-id" },
  ]) {
    assert.equal(isIsolatedTestEmailEnvironment(mutated), false);
  }

  const events: unknown[] = [];
  const transport = createEmailTransport({
    environment: "production",
    provider: "capture",
    logger: (event) => events.push(event),
    testEnvironment: isolatedIdentity,
  });
  await transport.send(message);
  assert.deepEqual(events, [
    {
      event: "email_captured",
      provider: "capture",
      kind: "verification",
      recipientDomain: "example.com",
    },
  ]);
  assert.equal(JSON.stringify(events).includes("secret-token"), false);

  assert.throws(
    () =>
      createEmailTransport({
        environment: "production",
        provider: "capture",
        testEnvironment: {
          ...isolatedIdentity,
          VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED: "false",
        },
      }),
    (error: unknown) => error instanceof EmailDeliveryError && error.code === "EMAIL_CONFIG",
  );
  assert.throws(
    () =>
      createEmailTransport({
        environment: "production",
        provider: "ses",
        testEnvironment: isolatedIdentity,
      }),
    (error: unknown) => error instanceof EmailDeliveryError && error.code === "EMAIL_CONFIG",
  );
});

void test("SES transport constructs a private, text and HTML verification message", async () => {
  let command: SendEmailCommand | undefined;
  const events: string[] = [];
  const transport = createSesTransport({
    region: "eu-west-1",
    from: "no-reply@example.com",
    configurationSet: "vivid-events",
    client: {
      async send(value) {
        command = value as unknown as SendEmailCommand;
        return {};
      },
    },
    logger: (event) => events.push(event.event),
  });

  await transport.send(message);

  assert.equal(command?.input.FromEmailAddress, "no-reply@example.com");
  assert.deepEqual(command?.input.Destination?.ToAddresses, ["creator@example.com"]);
  assert.equal(command?.input.ConfigurationSetName, "vivid-events");
  assert.equal(command?.input.Content?.Simple?.Body?.Text?.Data?.includes("secret-token"), true);
  assert.equal(command?.input.Content?.Simple?.Body?.Html?.Data?.includes("secret-token"), true);
  assert.deepEqual(events, ["email_send_attempted", "email_accepted"]);
});

void test("SES throttling retries but permanent failures do not", async () => {
  let throttledAttempts = 0;
  const throttled = createSesTransport({
    region: "eu-west-1",
    from: "no-reply@example.com",
    client: {
      async send() {
        throttledAttempts += 1;
        const error = Object.assign(new Error("throttled"), {
          name: "ThrottlingException",
          $metadata: { httpStatusCode: 429 },
        });
        throw error;
      },
    },
  });
  await assert.rejects(
    sendWithRetry(throttled, message, { maxAttempts: 2, sleep: async () => undefined }),
    (error: unknown) => error instanceof EmailDeliveryError && error.retryable,
  );
  assert.equal(throttledAttempts, 2);

  let permanentAttempts = 0;
  const permanent = createSesTransport({
    region: "eu-west-1",
    from: "no-reply@example.com",
    client: {
      async send() {
        permanentAttempts += 1;
        const error = Object.assign(new Error("rejected"), {
          name: "MessageRejected",
          $metadata: { httpStatusCode: 400 },
        });
        throw error;
      },
    },
  });
  await assert.rejects(
    sendWithRetry(permanent, message, { maxAttempts: 3, sleep: async () => undefined }),
    (error: unknown) => error instanceof EmailDeliveryError && !error.retryable,
  );
  assert.equal(permanentAttempts, 1);
});

void test("retry is bounded and backs off only retryable provider errors", async () => {
  let attempts = 0;
  const sleeps: number[] = [];
  const transport = {
    async send() {
      attempts += 1;
      if (attempts < 3) {
        throw new EmailDeliveryError("temporary", {
          code: "EMAIL_PROVIDER",
          retryable: true,
        });
      }
    },
  };

  await sendWithRetry(transport, message, {
    maxAttempts: 3,
    delayMs: 10,
    sleep: async (ms) => {
      sleeps.push(ms);
    },
  });

  assert.equal(attempts, 3);
  assert.deepEqual(sleeps, [10, 20]);
});

void test("non-retryable delivery errors are returned immediately", async () => {
  let attempts = 0;
  await assert.rejects(
    sendWithRetry(
      {
        async send() {
          attempts += 1;
          throw new EmailDeliveryError("invalid configuration", {
            code: "EMAIL_CONFIG",
            retryable: false,
          });
        },
      },
      message,
    ),
    (error: unknown) => error instanceof EmailDeliveryError && error.code === "EMAIL_CONFIG",
  );
  assert.equal(attempts, 1);
});

void test("verification email escapes HTML while retaining the plain link", () => {
  const content = verificationEmail("A <creator>", "https://vivid.test/?token=\"x\"");
  assert.equal(content.html.includes("&lt;creator&gt;"), true);
  assert.equal(content.html.includes("&quot;x&quot;"), true);
  assert.equal(content.text.includes('token="x"'), true);
});

void test("password reset email uses the secure reset destination", () => {
  const content = passwordResetEmail("Creator", "https://vivid.test/auth/reset-password?token=secret");
  assert.equal(content.subject, "Reset your Vivid Gen password");
  assert.equal(content.text.includes("https://vivid.test/auth/reset-password?token=secret"), true);
  assert.equal(content.html.includes("Reset password"), true);
});
