
import { betterAuth } from "better-auth";
import { prismaAdapter } from "better-auth/adapters/prisma";
import { Polar } from "@polar-sh/sdk";
import {
  polar,
  checkout,
  portal,
  webhooks,
} from "@polar-sh/better-auth";

import { db } from "~/server/db";
import { backendFetch } from "~/lib/backend";
import { env } from "~/env";
import {
  createEmailTransport,
  isIsolatedTestEmailEnvironment,
  isSyntheticEmailEnvironment,
  passwordResetEmail,
  sendWithRetry,
  verificationEmail,
} from "~/lib/email/transport";

// Sign-up must not call Polar in the isolated acceptance runtime. Both the
// existing isolated-test identity and the staging synthetic identity suppress
// the plugin entirely, so no customer or checkout request leaves the host.
const syntheticEnvironment = {
  APP_ENV: process.env.APP_ENV,
  VIVIDGEN_EXTERNAL_EFFECTS_DISABLED:
    process.env.VIVIDGEN_EXTERNAL_EFFECTS_DISABLED,
  VIVIDGEN_SYNTHETIC_INSTANCE_ID: process.env.VIVIDGEN_SYNTHETIC_INSTANCE_ID,
  VIVIDGEN_EXPECTED_SYNTHETIC_INSTANCE_ID:
    process.env.VIVIDGEN_EXPECTED_SYNTHETIC_INSTANCE_ID,
};
const testEnvironment = {
  APP_ENV: process.env.APP_ENV,
  VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED:
    process.env.VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED,
  VIVIDGEN_TEST_INSTANCE_ID: process.env.VIVIDGEN_TEST_INSTANCE_ID,
  VIVIDGEN_EXPECTED_TEST_INSTANCE_ID:
    process.env.VIVIDGEN_EXPECTED_TEST_INSTANCE_ID,
};
const externalEffectsDisabled =
  isIsolatedTestEmailEnvironment(testEnvironment) ||
  isSyntheticEmailEnvironment(syntheticEnvironment);

const polarClient = new Polar({
  accessToken: env.POLAR_ACCESS_TOKEN,
  server: env.POLAR_SERVER,
});

const betterAuthUrl = env.BETTER_AUTH_URL ?? "http://localhost:3001";
const trustedOrigins = (env.BETTER_AUTH_TRUSTED_ORIGINS ?? betterAuthUrl)
  .split(",")
  .map((origin) => origin.trim())
  .filter(Boolean);

// Local production runs (`next start` on http://localhost) still need a
// working cookie and trusted origin. Real deployments are HTTPS and remain
// strict: a non-HTTPS, non-loopback origin is rejected, and secure cookies are
// enabled whenever the configured base URL is HTTPS.
const isLocalHttpOrigin = (origin: string) =>
  /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin);
const secureCookies = betterAuthUrl.startsWith("https://");

if (env.NODE_ENV === "production") {
  if (!env.BETTER_AUTH_URL || !env.BETTER_AUTH_TRUSTED_ORIGINS) {
    throw new Error("BETTER_AUTH_URL and BETTER_AUTH_TRUSTED_ORIGINS are required in production");
  }
  if (
    trustedOrigins.some(
      (origin) => origin === "*" || (!origin.startsWith("https://") && !isLocalHttpOrigin(origin)),
    )
  ) {
    throw new Error("Production Better Auth trusted origins must be explicit HTTPS origins (loopback HTTP is allowed for local testing)");
  }
}

const emailTransport = createEmailTransport({
  environment: env.NODE_ENV,
  provider: env.EMAIL_PROVIDER,
  region: env.SES_REGION,
  from: env.SES_FROM_EMAIL,
  configurationSet: env.SES_CONFIGURATION_SET,
  logger: (event) => console.info(JSON.stringify(event)),
  testEnvironment,
  syntheticEnvironment,
});

export const auth = betterAuth({
  secret: env.BETTER_AUTH_SECRET,
  baseURL: betterAuthUrl,
  trustedOrigins,
  advanced: {
    useSecureCookies: secureCookies,
  },
  database: prismaAdapter(db, {
    provider: "postgresql",
  }),

  emailAndPassword: {
    enabled: true,
    resetPasswordTokenExpiresIn: 60 * 60,
    revokeSessionsOnPasswordReset: true,
    sendResetPassword: async ({ user, url }) => {
      const content = passwordResetEmail(user.name, url);
      await sendWithRetry(emailTransport, {
        kind: "password-reset",
        to: user.email,
        ...content,
      });
    },
  },

  emailVerification: {
    sendOnSignUp: true,
    expiresIn: 60 * 60,
    sendVerificationEmail: async ({ user, url }) => {
      const content = verificationEmail(user.name, url);
      await sendWithRetry(emailTransport, {
        kind: "verification",
        to: user.email,
        ...content,
      });
    },
  },

  rateLimit: {
    enabled: true,
    customRules: {
      "/send-verification-email": {
        window: 60,
        max: 3,
      },
      "/request-password-reset": {
        window: 60,
        max: 3,
      },
    },
  },

  logger: {
    level: "error",
    log: (level, message) => {
      console.error(JSON.stringify({ event: "auth_error", level, message }));
    },
  },

  plugins: [
    ...(externalEffectsDisabled
      ? []
      : [
          polar({
            client: polarClient,
            createCustomerOnSignUp: true,

            use: [
              checkout({
                products: [
                  {
                    productId: env.NEXT_PUBLIC_SMALL_CREDIT_ID,
                    slug: "small",
                  },
                  {
                    productId: env.NEXT_PUBLIC_MEDIUM_CREDIT_ID,
                    slug: "medium",
                  },
                  {
                    productId: env.NEXT_PUBLIC_LARGE_CREDIT_ID,
                    slug: "large",
                  },
                ],
                successUrl: "/?purchase_success=true",
                authenticatedUsersOnly: true,
              }),

              portal(),

              webhooks({
                secret: env.POLAR_WEBHOOK_SECRET,

                onOrderPaid: async (order) => {
                  const externalCustomerId =
                    order.data.customer.externalId;

                  if (!externalCustomerId) {
                    throw new Error(
                      "No external customer ID found",
                    );
                  }

                  const productId = order.data.productId;

                  // Ignore orders without a product ID.
                  if (!productId) {
                    return;
                  }

                  const creditProductIds = new Set<string>([
                    env.NEXT_PUBLIC_SMALL_CREDIT_ID,
                    env.NEXT_PUBLIC_MEDIUM_CREDIT_ID,
                    env.NEXT_PUBLIC_LARGE_CREDIT_ID,
                  ]);

                  // Ignore products that do not represent credit top-ups.
                  if (!creditProductIds.has(productId)) {
                    return;
                  }

                  // FastAPI owns the authoritative credit balance and
                  // immutable ledger. Polar's order ID provides the
                  // idempotency key for webhook retries.
                  await backendFetch<{
                    credits_added: number;
                    balance: number;
                    duplicate_webhook: boolean;
                  }>(
                    externalCustomerId,
                    "/credits/purchase",
                    {
                      method: "POST",
                      body: JSON.stringify({
                        order_id: order.data.id,
                        product_id: productId,
                      }),
                    },
                  );
                },
              }),
            ],
          }),
        ]),
  ],
});
