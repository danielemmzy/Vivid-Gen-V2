import { defineConfig, devices } from "@playwright/test";
import { validatePlaywrightIsolation } from "./e2e/playwright-isolation.ts";

const baseURL = validatePlaywrightIsolation(process.env);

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
