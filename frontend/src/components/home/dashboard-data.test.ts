import assert from "node:assert/strict";
import test from "node:test";
import { isNextRedirectError, readDashboard } from "./dashboard-data.ts";

void test("dashboard preserves Next redirect errors from expired sessions", () => {
  assert.equal(
    isNextRedirectError({
      digest: "NEXT_REDIRECT;push;/auth/sign-in;307;",
    }),
    true,
  );
  assert.equal(isNextRedirectError(new Error("backend unavailable")), false);
});

void test("dashboard turns a data read failure into an unavailable value", async () => {
  assert.equal(await readDashboard(Promise.reject(new Error("offline"))), null);
});

void test("dashboard does not swallow an authentication redirect", async () => {
  const redirect = {
    digest: "NEXT_REDIRECT;push;/auth/sign-in;307;",
  };
  await assert.rejects(readDashboard(Promise.reject(redirect)), (error) => {
    return error === redirect;
  });
});
