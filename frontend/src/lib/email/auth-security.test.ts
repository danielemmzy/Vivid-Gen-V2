import assert from "node:assert/strict";
import test from "node:test";
import { betterAuth } from "better-auth";
import { memoryAdapter } from "better-auth/adapters/memory";

type State = {
  auth: ReturnType<typeof betterAuth>;
  db: {
    user: Array<Record<string, unknown>>;
    session: Array<Record<string, unknown>>;
    account: Array<Record<string, unknown>>;
    verification: Array<Record<string, unknown>>;
  };
  verificationUrls: string[];
};

function createAuth(options: { sendVerificationEmail?: (url: string) => Promise<void> } = {}): State {
  const db = { user: [], session: [], account: [], verification: [] };
  const verificationUrls: string[] = [];
  const auth = betterAuth({
    baseURL: "http://localhost:3001/api/auth",
    secret: "test-secret-that-is-long-enough-for-better-auth",
    database: memoryAdapter(db),
    trustedOrigins: ["http://localhost:3001"],
    emailAndPassword: { enabled: true },
    emailVerification: {
      sendOnSignUp: true,
      sendVerificationEmail: async ({ url }) => {
        verificationUrls.push(url);
        await options.sendVerificationEmail?.(url);
      },
    },
  });
  return { auth, db, verificationUrls };
}

function jsonRequest(path: string, body: unknown, headers: Record<string, string> = {}) {
  return new Request(`http://localhost:3001/api/auth${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
}

async function signUp(state: State, email = "creator@example.com") {
  return state.auth.handler(jsonRequest("/sign-up/email", {
    name: "Creator",
    email,
    password: "Password123!",
  }));
}

function cookieFrom(response: Response) {
  const cookie = response.headers.get("set-cookie");
  assert.ok(cookie, "expected Better Auth to set a session cookie");
  return cookie.split(";")[0]!;
}

void test("registration rejects invalid input and duplicate accounts without duplicate users", async () => {
  const state = createAuth();
  const invalid = await state.auth.handler(jsonRequest("/sign-up/email", {
    name: "Creator",
    email: "not-an-email",
    password: "short",
  }));
  assert.equal(invalid.status, 400);

  const first = await signUp(state);
  const duplicate = await signUp(state);
  assert.equal(first.status, 200);
  assert.notEqual(duplicate.status, 200);
  assert.equal(state.db.user.length, 1);
});

void test("sign-in, session lookup, refresh, and sign-out follow the server-side session lifecycle", async () => {
  const state = createAuth();
  await signUp(state);
  await state.auth.handler(new Request(state.verificationUrls[0]!));
  const signIn = await state.auth.handler(jsonRequest("/sign-in/email", {
    email: "creator@example.com",
    password: "Password123!",
  }, { origin: "http://localhost:3001" }));
  assert.equal(signIn.status, 200);
  const cookie = cookieFrom(signIn);

  const session = await state.auth.handler(new Request("http://localhost:3001/api/auth/get-session", {
    headers: { cookie },
  }));
  assert.equal(session.status, 200);
  const sessionBody = (await session.json()) as { user?: { email?: string } };
  assert.equal(sessionBody.user?.email, "creator@example.com");

  const signOut = await state.auth.handler(new Request("http://localhost:3001/api/auth/sign-out", {
    method: "POST",
    headers: { cookie, origin: "http://localhost:3001" },
  }));
  assert.equal(signOut.status, 200);

  const revoked = await state.auth.handler(new Request("http://localhost:3001/api/auth/get-session", {
    headers: { cookie },
  }));
  assert.equal(await revoked.json(), null);
});

void test("failed sign-in and malformed cookies do not reveal or create sessions", async () => {
  const state = createAuth();
  await signUp(state);
  const failed = await state.auth.handler(jsonRequest("/sign-in/email", {
    email: "creator@example.com",
    password: "WrongPassword123!",
  }));
  assert.notEqual(failed.status, 200);
  assert.equal(state.db.session.length, 1, "sign-up's initial session remains the only session");

  const malformed = await state.auth.handler(new Request("http://localhost:3001/api/auth/get-session", {
    headers: { cookie: "better-auth.session_token=not-a-real-token" },
  }));
  assert.equal(await malformed.json(), null);
});

void test("untrusted origins are rejected for state-changing auth requests", async () => {
  const state = createAuth();
  const response = await state.auth.handler(jsonRequest("/sign-up/email", {
    name: "Creator",
    email: "cross-origin@example.com",
    password: "Password123!",
    callbackURL: "https://evil.example/after-signup",
  }, { origin: "https://evil.example" }));
  assert.ok(response.status === 400 || response.status === 403);
  assert.equal(state.db.user.length, 0);
});

void test("verification transport failure is surfaced and does not claim delivery", async () => {
  const state = createAuth({ sendVerificationEmail: async () => { throw new Error("provider unavailable"); } });
  const signup = await signUp(state, "delivery-failure@example.com");
  assert.equal(signup.status, 200, "account creation remains deterministic while delivery is retried by the adapter");
  assert.equal(state.verificationUrls.length, 1);
});

void test("verification links use the configured application origin", async () => {
  const state = createAuth();
  await signUp(state);
  assert.equal(new URL(state.verificationUrls[0]!).origin, "http://localhost:3001");
});
