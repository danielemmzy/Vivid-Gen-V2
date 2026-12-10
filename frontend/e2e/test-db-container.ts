import { execFileSync } from "node:child_process";

/** Resolve only the PostgreSQL container from the isolated test Compose project. */
export function isolatedPostgresContainer(): string {
  const containerId = execFileSync(
    "docker",
    [
      "compose",
      "-p",
      "vividgen-p0-test",
      "-f",
      "../backend/docker-compose.test.yml",
      "ps",
      "-q",
      "test-postgres",
    ],
    { encoding: "utf8" },
  ).trim();
  if (!containerId) throw new Error("The isolated V2 PostgreSQL test service is not running");
  return containerId;
}
