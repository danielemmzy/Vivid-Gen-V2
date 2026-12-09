import { expect, test } from "@playwright/test";

/**
 * Phase 0 browser scaffold. Editor-specific journeys (Overview default, Edit
 * unlock, autosave/409, preview label) are added with the editor shell in
 * Phase 3. These smoke checks prove the runner, server, and routing work.
 *
 * Gated so `npm run test:e2e` never starts a production build by accident in a
 * developer's checkout unless they opt in:
 *   PLAYWRIGHT_E2E=1 npm run test:e2e
 */
const enabled = process.env.PLAYWRIGHT_E2E === "1";

test.skip(
  !enabled,
  "Set PLAYWRIGHT_E2E=1 (and optionally PLAYWRIGHT_BASE_URL) to run browser tests.",
);

test("landing page responds and renders", async ({ page }) => {
  const response = await page.goto("/");

  expect(response?.status()).toBe(200);
  await expect(page.locator("body")).toBeVisible();
});

test("sign-in route responds and renders an auth surface", async ({ page }) => {
  const response = await page.goto("/auth/sign-in");

  expect(response?.status()).toBe(200);
  await expect(page.locator("body")).toBeVisible();
  await expect(
    page.getByText(/sign in|welcome back|good to have you back/i).first(),
  ).toBeVisible();
});

test("unknown project ids do not crash the shell", async ({ page }) => {
  const response = await page.goto("/projects/does-not-exist");

  // Unauthenticated visitors are redirected to auth; authenticated ones get a
  // not-found surface. Neither may be a 500.
  expect(response?.status() ?? 200).toBeLessThan(500);
  await expect(page.locator("body")).toBeVisible();
});
