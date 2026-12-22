import {
  SESv2Client,
  SendEmailCommand,
  type SendEmailCommandInput,
} from "@aws-sdk/client-sesv2";

export type EmailKind = "verification" | "password-reset";

export type EmailMessage = {
  kind: EmailKind;
  to: string;
  subject: string;
  text: string;
  html: string;
};

export type EmailTransport = {
  send(message: EmailMessage): Promise<void>;
};

export type EmailEvent = {
  event:
    | "email_send_attempted"
    | "email_accepted"
    | "email_failed"
    | "email_captured";
  provider: "ses" | "capture";
  kind: EmailKind;
  recipientDomain: string;
  retryable?: boolean;
  providerStatus?: number;
};

export class EmailDeliveryError extends Error {
  readonly code: "EMAIL_CONFIG" | "EMAIL_PROVIDER" | "EMAIL_RETRY_EXHAUSTED";
  readonly retryable: boolean;
  readonly providerStatus?: number;

  constructor(
    message: string,
    options: {
      code: EmailDeliveryError["code"];
      retryable: boolean;
      providerStatus?: number;
      cause?: unknown;
    },
  ) {
    super(message, { cause: options.cause });
    this.name = "EmailDeliveryError";
    this.code = options.code;
    this.retryable = options.retryable;
    this.providerStatus = options.providerStatus;
  }
}

export type CaptureLogger = (event: EmailEvent) => void;

export type TestIsolationEnvironment = {
  APP_ENV?: string;
  VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED?: string;
  VIVIDGEN_TEST_INSTANCE_ID?: string;
  VIVIDGEN_EXPECTED_TEST_INSTANCE_ID?: string;
};

export type SyntheticIsolationEnvironment = {
  APP_ENV?: string;
  VIVIDGEN_EXTERNAL_EFFECTS_DISABLED?: string;
  VIVIDGEN_SYNTHETIC_INSTANCE_ID?: string;
  VIVIDGEN_EXPECTED_SYNTHETIC_INSTANCE_ID?: string;
};

const CANONICAL_UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/**
 * Production capture delivery is allowed only inside the explicit isolated
 * acceptance runtime, never as a default production configuration.
 */
export function isIsolatedTestEmailEnvironment(
  values: TestIsolationEnvironment = {},
): boolean {
  const instanceId = values.VIVIDGEN_TEST_INSTANCE_ID;
  return (
    values.APP_ENV === "test" &&
    values.VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED === "true" &&
    typeof instanceId === "string" &&
    CANONICAL_UUID.test(instanceId) &&
    values.VIVIDGEN_EXPECTED_TEST_INSTANCE_ID === instanceId
  );
}

/**
 * The staging rehearsal runs a production Next.js build with external effects
 * disabled. It is accepted only outside production, with the synthetic flag
 * and a canonical, matching instance identity pair.
 */
export function isSyntheticEmailEnvironment(
  values: SyntheticIsolationEnvironment = {},
): boolean {
  const instanceId = values.VIVIDGEN_SYNTHETIC_INSTANCE_ID;
  return (
    values.APP_ENV !== undefined &&
    values.APP_ENV !== "production" &&
    values.VIVIDGEN_EXTERNAL_EFFECTS_DISABLED === "true" &&
    typeof instanceId === "string" &&
    CANONICAL_UUID.test(instanceId) &&
    values.VIVIDGEN_EXPECTED_SYNTHETIC_INSTANCE_ID === instanceId
  );
}

export function createCaptureTransport(
  logger: CaptureLogger = () => undefined,
): EmailTransport {
  return {
    async send(message) {
      logger({
        event: "email_captured",
        provider: "capture",
        kind: message.kind,
        recipientDomain: message.to.split("@")[1] ?? "unknown",
      });
    },
  };
}

export type SesClient = Pick<SESv2Client, "send">;

export function createSesTransport(options: {
  client?: SesClient;
  region: string;
  from: string;
  configurationSet?: string;
  logger?: (event: EmailEvent) => void;
}): EmailTransport {
  if (!options.region || !options.from) {
    throw new EmailDeliveryError("SES email configuration is incomplete", {
      code: "EMAIL_CONFIG",
      retryable: false,
    });
  }

  const client = options.client ?? new SESv2Client({ region: options.region });
  const logger = options.logger ?? (() => undefined);

  return {
    async send(message) {
      const input: SendEmailCommandInput = {
        FromEmailAddress: options.from,
        Destination: { ToAddresses: [message.to] },
        ...(options.configurationSet
          ? { ConfigurationSetName: options.configurationSet }
          : {}),
        Content: {
          Simple: {
            Subject: { Data: message.subject, Charset: "UTF-8" },
            Body: {
              Text: { Data: message.text, Charset: "UTF-8" },
              Html: { Data: message.html, Charset: "UTF-8" },
            },
          },
        },
      };

      const recipientDomain = message.to.split("@")[1] ?? "unknown";
      logger({
        event: "email_send_attempted",
        provider: "ses",
        kind: message.kind,
        recipientDomain,
      });

      try {
        await client.send(new SendEmailCommand(input));
        logger({
          event: "email_accepted",
          provider: "ses",
          kind: message.kind,
          recipientDomain,
        });
      } catch (cause) {
        const { retryable, providerStatus } = classifySesError(cause);
        logger({
          event: "email_failed",
          provider: "ses",
          kind: message.kind,
          recipientDomain,
          retryable,
          ...(providerStatus ? { providerStatus } : {}),
        });
        throw new EmailDeliveryError("SES rejected the email request", {
          code: "EMAIL_PROVIDER",
          retryable,
          providerStatus,
          cause,
        });
      }
    },
  };
}

export async function sendWithRetry(
  transport: EmailTransport,
  message: EmailMessage,
  options: {
    maxAttempts?: number;
    delayMs?: number;
    sleep?: (ms: number) => Promise<void>;
  } = {},
): Promise<void> {
  const maxAttempts = Math.max(1, options.maxAttempts ?? 3);
  const delayMs = Math.max(0, options.delayMs ?? 250);
  const sleep = options.sleep ?? ((ms: number) => new Promise((resolve) => setTimeout(resolve, ms)));
  let lastError: unknown;

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      await transport.send(message);
      return;
    } catch (cause) {
      lastError = cause;
      if (!(cause instanceof EmailDeliveryError) || !cause.retryable || attempt === maxAttempts) {
        throw cause;
      }
      await sleep(delayMs * 2 ** (attempt - 1));
    }
  }

  throw new EmailDeliveryError("Email delivery retries exhausted", {
    code: "EMAIL_RETRY_EXHAUSTED",
    retryable: false,
    cause: lastError,
  });
}

export function createEmailTransport(options: {
  environment: "development" | "test" | "production";
  provider: "capture" | "ses";
  region?: string;
  from?: string;
  configurationSet?: string;
  logger?: CaptureLogger;
  testEnvironment?: TestIsolationEnvironment;
  syntheticEnvironment?: SyntheticIsolationEnvironment;
}): EmailTransport {
  if (options.environment === "production" && options.provider !== "ses") {
    const isolatedCaptureAllowed =
      options.provider === "capture" &&
      (isIsolatedTestEmailEnvironment(options.testEnvironment) ||
        isSyntheticEmailEnvironment(options.syntheticEnvironment));
    if (!isolatedCaptureAllowed) {
      throw new EmailDeliveryError(
        "Production email delivery must use SES; capture delivery is disabled outside the isolated test runtime",
        { code: "EMAIL_CONFIG", retryable: false },
      );
    }
  }

  if (options.provider === "capture") {
    return createCaptureTransport(options.logger);
  }

  if (!options.region || !options.from) {
    throw new EmailDeliveryError("Production SES region and sender are required", {
      code: "EMAIL_CONFIG",
      retryable: false,
    });
  }

  return createSesTransport({
    region: options.region,
    from: options.from,
    configurationSet: options.configurationSet,
    logger: options.logger,
  });
}

function classifySesError(cause: unknown): {
  retryable: boolean;
  providerStatus?: number;
} {
  const error = cause as {
    name?: string;
    $metadata?: { httpStatusCode?: number };
  };
  const providerStatus = error.$metadata?.httpStatusCode;
  const retryableNames = new Set([
    "InternalFailure",
    "RequestTimeout",
    "ServiceUnavailableException",
    "ThrottlingException",
    "TooManyRequestsException",
  ]);

  return {
    retryable:
      providerStatus === 429 ||
      (providerStatus !== undefined && providerStatus >= 500) ||
      (error.name !== undefined && retryableNames.has(error.name)),
    ...(providerStatus ? { providerStatus } : {}),
  };
}

function escapeHtml(value: string): string {
  return value.replace(
    /[&<>'\"]/g,
    (character) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[
        character
      ] ?? character,
  );
}

export function verificationEmail(userName: string, url: string): Omit<EmailMessage, "kind" | "to"> {
  const safeName = escapeHtml(userName || "there");
  const safeUrl = escapeHtml(url);
  return {
    subject: "Verify your Vivid Gen email",
    text: `Hi ${userName || "there"},\n\nVerify your Vivid Gen email within one hour:\n${url}\n\nIf you did not create this account, you can ignore this email.`,
    html: `<p>Hi ${safeName},</p><p>Verify your Vivid Gen email within one hour:</p><p><a href="${safeUrl}">Verify email</a></p><p>If you did not create this account, you can ignore this email.</p>`,
  };
}

export function passwordResetEmail(userName: string, url: string): Omit<EmailMessage, "kind" | "to"> {
  const safeName = escapeHtml(userName || "there");
  const safeUrl = escapeHtml(url);
  return {
    subject: "Reset your Vivid Gen password",
    text: `Hi ${userName || "there"},\n\nReset your Vivid Gen password within one hour:\n${url}\n\nIf you did not request this, you can ignore this email.`,
    html: `<p>Hi ${safeName},</p><p>Reset your Vivid Gen password within one hour:</p><p><a href="${safeUrl}">Reset password</a></p><p>If you did not request this, you can ignore this email.</p>`,
  };
}
