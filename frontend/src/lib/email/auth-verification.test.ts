import assert from "node:assert/strict";
import test from "node:test";
import { betterAuth } from "better-auth";
import { memoryAdapter } from "better-auth/adapters/memory";

type TestState = {
  auth: ReturnType<typeof betterAuth>;
  db: {
    user: Array<{ email: string; emailVerified: boolean }>;
    session: unknown[];
    account: unknown[];
    verification: unknown[];
  };
  sentUrls: string[];
  verificationCallbacks: number;
};

function createTestAuth(expiresIn = 3600): TestState {
  const db = {
    user: [],
    session: [],
    account: [],
    verification: [],
  };
  const sentUrls: string[] = [];
  let verificationCallbacks = 0;
  const auth = betterAuth({
    baseURL: "http://localhost/api/auth",
    secret: "test-secret-that-is-long-enough-for-better-auth",
    database: memoryAdapter(db),
    emailAndPassword: { enabled: true },
    emailVerification: {
      sendOnSignUp: true,
      expiresIn,
      sendVerificationEmail: async ({ url }) => {
        sentUrls.push(url);
      },
      onEmailVerification: async () => {
        verificationCallbacks += 1;
      },
    },
    rateLimit: {
      enabled: true,
      customRules: {
        "/send-verification-email": { window: 60, max: 3 },
      },
    },
  });
  return { auth, db, sentUrls, get verificationCallbacks() { return verificationCallbacks; } } as TestState;
}

async function signUp(state: TestState, email = "creator@example.com") {
  return state.auth.handler(
    new Request("http://localhost/api/auth/sign-up/email", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name: "Creator", email, password: "Password123!" }),
    }),
  );
}

void test("sign-up sends a verification link that verifies only its intended account", async () => {
  const state = createTestAuth();
  const signup = await signUp(state);
  assert.equal(signup.status, 200);
  assert.equal(state.sentUrls.length, 1);

  const verified = await state.auth.handler(new Request(state.sentUrls[0]!));
  assert.equal(verified.status, 302);
  assert.equal(verified.headers.get("location"), "/");
  assert.equal(state.db.user[0]?.emailVerified, true);
  assert.equal(state.verificationCallbacks, 1);
});

void test("replaying a consumed verification link is idempotent and does not invoke verification again", async () => {
  const state = createTestAuth();
  await signUp(state);
  const url = state.sentUrls[0]!;

  await state.auth.handler(new Request(url));
  const replay = await state.auth.handler(new Request(url));

  assert.equal(replay.status, 302);
  assert.equal(replay.headers.get("location"), "/");
  assert.equal(state.db.user[0]?.emailVerified, true);
  assert.equal(state.verificationCallbacks, 1);
});

void test("invalid and expired verification links are rejected", async () => {
  const invalidState = createTestAuth();
  const invalid = await invalidState.auth.handler(
    new Request("http://localhost/api/auth/verify-email?token=invalid&callbackURL=%2Fauth%2Femail-verification"),
  );
  assert.equal(invalid.status, 302);
  assert.equal(invalid.headers.get("location"), "/auth/email-verification?error=invalid_token");

  const expiredState = createTestAuth(-1);
  await signUp(expiredState, "expired@example.com");
  const expired = await expiredState.auth.handler(
    new Request(expiredState.sentUrls[0]!),
  );
  assert.equal(expired.status, 302);
  assert.equal(expired.headers.get("location"), "/?error=token_expired");
  assert.equal(expiredState.db.user[0]?.emailVerified, false);
});

void test("verification resend endpoint is rate limited", async () => {
  const state = createTestAuth();
  await signUp(state);
  const statuses: number[] = [];

  for (let attempt = 0; attempt < 4; attempt += 1) {
    const response = await state.auth.handler(
      new Request("http://localhost/api/auth/send-verification-email", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-forwarded-for": "127.0.0.1",
        },
        body: JSON.stringify({ email: "creator@example.com" }),
      }),
    );
    statuses.push(response.status);
  }

  assert.deepEqual(statuses, [200, 200, 200, 429]);
});
