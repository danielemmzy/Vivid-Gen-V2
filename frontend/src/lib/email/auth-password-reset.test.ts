import assert from "node:assert/strict";
import test from "node:test";
import { betterAuth } from "better-auth";
import { memoryAdapter } from "better-auth/adapters/memory";

type TestState = {
  auth: ReturnType<typeof betterAuth>;
  db: {
    user: Array<Record<string, unknown>>;
    session: Array<Record<string, unknown>>;
    account: Array<Record<string, unknown>>;
    verification: Array<Record<string, unknown>>;
  };
  resetUrls: string[];
};

function createTestAuth(expiresIn = 3600): TestState {
  const db = { user: [], session: [], account: [], verification: [] };
  const resetUrls: string[] = [];
  const auth = betterAuth({
    baseURL: "http://localhost/api/auth",
    secret: "test-secret-that-is-long-enough-for-better-auth",
    database: memoryAdapter(db),
    emailAndPassword: {
      enabled: true,
      resetPasswordTokenExpiresIn: expiresIn,
      revokeSessionsOnPasswordReset: true,
      sendResetPassword: async ({ url }) => {
        resetUrls.push(url);
      },
    },
    rateLimit: {
      enabled: true,
      customRules: {
        "/request-password-reset": { window: 60, max: 3 },
      },
    },
  });
  return { auth, db, resetUrls };
}

async function signUp(state: TestState, email: string) {
  return state.auth.handler(
    new Request("http://localhost/api/auth/sign-up/email", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ name: "Creator", email, password: "OldPassword123!" }),
    }),
  );
}

async function requestReset(state: TestState, email: string, ip = "127.0.0.1") {
  return state.auth.handler(
    new Request("http://localhost/api/auth/request-password-reset", {
      method: "POST",
      headers: {
        "content-type": "application/json",
          "x-forwarded-for": ip,
      },
      body: JSON.stringify({ email, redirectTo: "/auth/reset-password" }),
    }),
  );
}

void test("forgot-password responses are generic for existing and unknown accounts", async () => {
  const state = createTestAuth();
  await signUp(state, "known@example.com");

  const existing = await requestReset(state, "known@example.com", "127.0.0.2");
  const unknown = await requestReset(state, "unknown@example.com", "127.0.0.2");

  assert.equal(existing.status, 200);
  assert.equal(unknown.status, 200);
  assert.deepEqual(await existing.json(), await unknown.json());
  assert.equal(state.resetUrls.length, 1);
});

void test("reset link updates the password and revokes existing sessions", async () => {
  const state = createTestAuth();
  const signup = await signUp(state, "reset@example.com");
  const sessionCookie = signup.headers.get("set-cookie");
  await requestReset(state, "reset@example.com", "127.0.0.3");
  const resetUrl = new URL(state.resetUrls[0]!);
  const token = resetUrl.pathname.split("/").pop()!;

  const callback = await state.auth.handler(new Request(state.resetUrls[0]!));
  assert.equal(callback.status, 302);
  assert.equal(callback.headers.get("location"), "http://localhost/auth/reset-password?token=" + token);

  const reset = await state.auth.handler(
    new Request("http://localhost/api/auth/reset-password", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token, newPassword: "NewPassword456!" }),
    }),
  );
  assert.equal(reset.status, 200);
  assert.deepEqual(await reset.json(), { status: true });
  assert.equal(state.db.verification.length, 0);
  assert.equal(state.db.session.length, 0);
  assert.ok(sessionCookie);
});

void test("invalid, expired, and replayed reset tokens are rejected", async () => {
  const invalidState = createTestAuth();
  const invalid = await invalidState.auth.handler(
    new Request("http://localhost/api/auth/reset-password", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token: "invalid", newPassword: "NewPassword456!" }),
    }),
  );
  assert.equal(invalid.status, 400);

  const expiredState = createTestAuth(-1);
  await signUp(expiredState, "expired-reset@example.com");
  await requestReset(expiredState, "expired-reset@example.com", "127.0.0.4");
  const expiredToken = new URL(expiredState.resetUrls[0]!).pathname.split("/").pop()!;
  const expired = await expiredState.auth.handler(
    new Request("http://localhost/api/auth/reset-password", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token: expiredToken, newPassword: "NewPassword456!" }),
    }),
  );
  assert.equal(expired.status, 400);

  const replayState = createTestAuth();
  await signUp(replayState, "replay-reset@example.com");
  await requestReset(replayState, "replay-reset@example.com", "127.0.0.5");
  const replayToken = new URL(replayState.resetUrls[0]!).pathname.split("/").pop()!;
  const first = await replayState.auth.handler(
    new Request("http://localhost/api/auth/reset-password", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token: replayToken, newPassword: "NewPassword456!" }),
    }),
  );
  const replay = await replayState.auth.handler(
    new Request("http://localhost/api/auth/reset-password", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token: replayToken, newPassword: "AnotherPassword789!" }),
    }),
  );
  assert.equal(first.status, 200);
  assert.equal(replay.status, 400);
});

void test("password policy and reset-request rate limits are enforced", async () => {
  const state = createTestAuth();
  await signUp(state, "policy@example.com");
  await requestReset(state, "policy@example.com", "127.0.0.6");
  const token = new URL(state.resetUrls[0]!).pathname.split("/").pop()!;
  const shortPassword = await state.auth.handler(
    new Request("http://localhost/api/auth/reset-password", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token, newPassword: "short" }),
    }),
  );
  assert.equal(shortPassword.status, 400);

  const statuses: number[] = [];
  for (let attempt = 0; attempt < 4; attempt += 1) {
    statuses.push((await requestReset(state, "unknown-again@example.com", "127.0.0.7")).status);
  }
  assert.deepEqual(statuses, [200, 200, 200, 429]);
});
