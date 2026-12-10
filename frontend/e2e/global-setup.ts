import type { FullConfig } from "@playwright/test";
import { validatePlaywrightIsolation } from "./playwright-isolation.ts";

export default async function globalSetup(_config: FullConfig) {
  const baseURL = validatePlaywrightIsolation(process.env);
  const response = await fetch(`${baseURL}/api/test-isolation`, {
    cache: "no-store",
    signal: AbortSignal.timeout(8_000),
  });
  if (!response.ok) {
    throw new Error("The V2 browser app did not verify its PostgreSQL and backend test identities");
  }
  const identity = (await response.json()) as { isolated?: boolean; instance_id?: string };
  if (!identity.isolated || identity.instance_id !== process.env.VIVIDGEN_TEST_INSTANCE_ID) {
    throw new Error("The V2 browser app is connected to a different test instance");
  }
}
