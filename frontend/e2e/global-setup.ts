import { execFileSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { FullConfig } from "@playwright/test";

export default async function globalSetup(_config: FullConfig) {
  const instanceId = process.env.VIVIDGEN_TEST_INSTANCE_ID;
  const baseURL = process.env.PLAYWRIGHT_BASE_URL;
  if (!instanceId || baseURL !== "http://127.0.0.1:13001") {
    throw new Error("Playwright cannot prove an isolated V2 browser target");
  }

  // Inspect Compose labels, dedicated volumes, localhost port bindings and
  // the internal-only network before the first browser test can sign in/write.
  const verifier = resolve(
    dirname(fileURLToPath(import.meta.url)),
    "../../backend/scripts/verify_isolated_test_runtime.py",
  );
  const python =
    process.env.VIVIDGEN_TEST_PYTHON ?? (process.platform === "win32" ? "python" : "python3");
  execFileSync(python, [verifier], {
    env: process.env,
    stdio: "pipe",
    timeout: 30_000,
  });

  const response = await fetch(`${baseURL}/api/test-isolation`, {
    cache: "no-store",
    signal: AbortSignal.timeout(8_000),
  });
  if (!response.ok) {
    throw new Error("The V2 browser app did not verify its PostgreSQL and backend test identities");
  }
  const identity = (await response.json()) as { isolated?: boolean; instance_id?: string };
  if (!identity.isolated || identity.instance_id !== instanceId) {
    throw new Error("The V2 browser app is connected to a different test instance");
  }
}
