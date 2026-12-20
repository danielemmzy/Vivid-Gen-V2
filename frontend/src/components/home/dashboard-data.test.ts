import assert from "node:assert/strict";
import test from "node:test";
import {
  formatDashboardCount,
  processingMetricLabel,
  hasDashboardUnavailableData,
  isNextRedirectError,
  readDashboard,
} from "./dashboard-data.ts";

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
  const redirect = Object.assign(new Error("Redirecting"), {
    digest: "NEXT_REDIRECT;push;/auth/sign-in;307;",
  });
  await assert.rejects(readDashboard(Promise.reject(redirect)), (error) => {
    return error === redirect;
  });
});

void test("dashboard marks paged counts as lower bounds", () => {
  assert.equal(formatDashboardCount(5, false), "5");
  assert.equal(formatDashboardCount(50, true), "50+");
  assert.equal(formatDashboardCount(50, false), "50");
});

void test("processing metrics explicitly scope incomplete account reads", () => {
  assert.equal(processingMetricLabel(true), "Processing (recent)");
  assert.equal(processingMetricLabel(false), "Processing");
});

void test("dashboard retry banner is driven by any unavailable account data", () => {
  assert.equal(
    hasDashboardUnavailableData({
      generations: "ready",
      balance: "ready",
      transactions: "ready",
      projects: "ready",
    }),
    false,
  );
  assert.equal(
    hasDashboardUnavailableData({
      generations: "ready",
      balance: "ready",
      transactions: "unavailable",
      projects: "ready",
    }),
    true,
  );
});

void test("active sessions exclude finished projects", async () => {
  const { isActiveProject } = await import("./dashboard-data.ts");
  assert.equal(isActiveProject("generating"), true);
  assert.equal(isActiveProject("awaiting_approval"), true);
  assert.equal(isActiveProject("ready"), false);
  assert.equal(isActiveProject("failed"), false);
  assert.equal(isActiveProject("cancelled"), false);
});

void test("in-flight elapsed time never invents a progress value", async () => {
  const { formatElapsed } = await import("./dashboard-data.ts");
  const now = Date.parse("2026-12-20T12:00:00Z");
  assert.equal(formatElapsed("2026-12-20T11:59:45Z", now), "15s");
  assert.equal(formatElapsed("2026-12-20T11:57:00Z", now), "3m 0s");
  assert.equal(formatElapsed("2026-12-20T09:30:00Z", now), "2h 30m");
  assert.equal(formatElapsed(null, now), null);
  assert.equal(formatElapsed("not-a-date", now), null);
  // A clock skew that puts the start in the future cannot print a negative age.
  assert.equal(formatElapsed("2026-12-20T12:05:00Z", now), "0s");
});
