import { createHash } from "node:crypto";

const INTERNAL_FRONTEND_URL = "http://test-frontend:3000";

export function validatePlaywrightIsolation(env: NodeJS.ProcessEnv): string {
  const instance = env.VIVIDGEN_TEST_INSTANCE_ID ?? "";
  const token = env.VIVIDGEN_TEST_PREFLIGHT_TOKEN ?? "";
  if (env.PLAYWRIGHT_BASE_URL !== INTERNAL_FRONTEND_URL) {
    throw new Error("Playwright requires the isolated Compose frontend DNS endpoint");
  }
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(instance)) {
    throw new Error("Playwright requires a canonical isolated test instance identity");
  }
  if (env.VIVIDGEN_EXPECTED_TEST_INSTANCE_ID !== instance) {
    throw new Error("Playwright test instance identity did not match its expected identity");
  }
  if (env.VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED !== "true") {
    throw new Error("Playwright requires external effects to be disabled");
  }
  const expectedToken = createHash("sha256")
    .update(`vividgen-p0-test-browser-preflight:${instance}`)
    .digest("hex");
  if (token !== expectedToken) {
    throw new Error("Playwright requires the instance-bound host preflight handshake");
  }
  return INTERNAL_FRONTEND_URL;
}
