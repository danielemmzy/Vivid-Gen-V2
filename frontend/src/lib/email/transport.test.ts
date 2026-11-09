import assert from "node:assert/strict";
import test from "node:test";
import type { SendEmailCommand } from "@aws-sdk/client-sesv2";

import {
  createCaptureTransport,
  createEmailTransport,
  createSesTransport,
  EmailDeliveryError,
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

void test("SES transport constructs a private, text and HTML verification message", async () => {
  let command: SendEmailCommand | undefined;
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
  });

  await transport.send(message);

  assert.equal(command?.input.FromEmailAddress, "no-reply@example.com");
  assert.deepEqual(command?.input.Destination?.ToAddresses, ["creator@example.com"]);
  assert.equal(command?.input.ConfigurationSetName, "vivid-events");
  assert.equal(command?.input.Content?.Simple?.Body?.Text?.Data?.includes("secret-token"), true);
  assert.equal(command?.input.Content?.Simple?.Body?.Html?.Data?.includes("secret-token"), true);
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
