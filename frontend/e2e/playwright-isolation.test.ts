import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { validatePlaywrightIsolation } from "./playwright-isolation.ts";

const validEnv = (): NodeJS.ProcessEnv => ({
  PLAYWRIGHT_BASE_URL: "http://test-frontend:3000",
  VIVIDGEN_TEST_INSTANCE_ID: "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1",
  VIVIDGEN_EXPECTED_TEST_INSTANCE_ID: "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1",
  VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED: "true",
  VIVIDGEN_TEST_PREFLIGHT_TOKEN: createHash("sha256")
    .update("vividgen-p0-test-browser-preflight:9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1")
    .digest("hex"),
});

test("accepts the internal Compose frontend URL after host preflight", () => {
  assert.equal(validatePlaywrightIsolation(validEnv()), "http://test-frontend:3000");
});

test("rejects host loopback URLs that cannot route through the internal network", () => {
  const env = validEnv();
  env.PLAYWRIGHT_BASE_URL = "http://127.0.0.1:13001";
  assert.throws(() => validatePlaywrightIsolation(env), /Compose frontend DNS/);
});

test("rejects unsafe instance, effects, or absent host preflight handshake", () => {
  for (const [key, value] of [
    ["VIVIDGEN_EXPECTED_TEST_INSTANCE_ID", "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d000"],
    ["VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED", "false"],
    ["VIVIDGEN_TEST_PREFLIGHT_TOKEN", "a".repeat(64)],
  ] as const) {
    const env = validEnv();
    env[key] = value;
    assert.throws(() => validatePlaywrightIsolation(env));
  }
});
