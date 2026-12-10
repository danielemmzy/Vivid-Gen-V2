import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.PLAYWRIGHT_BASE_URL;
const expectedBaseURL = "http://127.0.0.1:13001";

if (baseURL !== expectedBaseURL) {
  throw new Error(`Playwright requires the isolated V2 frontend at ${expectedBaseURL}`);
}
if (!process.env.VIVIDGEN_TEST_INSTANCE_ID) {
  throw new Error("Playwright requires VIVIDGEN_TEST_INSTANCE_ID from the isolated test runtime");
}

export default defineConfig({
  testDir: "./e2e",
  outputDir: "test-results",
  fullyParallel: false,
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: "list",
  globalSetup: "./e2e/global-setup.ts",
  use: {
    baseURL,
    trace: "on-first-retry",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  // The isolation Compose project owns the app runtime. Never start/reuse a
  // developer server from Playwright because it may carry dev DB credentials.
  webServer: undefined,
});
