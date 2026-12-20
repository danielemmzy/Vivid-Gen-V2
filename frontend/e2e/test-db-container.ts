import { execFileSync } from "node:child_process";

const CONTAINER_ID = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;

/**
 * Resolve only the PostgreSQL container from the isolated test Compose
 * project. Use Docker's Compose labels instead of `docker compose ps` so this
 * helper never needs the generated runtime credentials in the host process.
 */
export function isolatedPostgresContainer(): string {
  const output = execFileSync(
    "docker",
    [
      "ps",
      "-q",
      "--filter",
      "label=com.docker.compose.project=vividgen-p0-test",
      "--filter",
      "label=com.docker.compose.service=test-postgres",
    ],
    { encoding: "utf8", timeout: 30_000 },
  ).trim();
  const ids = output.split(/\s+/).filter(Boolean);
  if (ids.length !== 1 || !CONTAINER_ID.test(ids[0] ?? "")) {
    throw new Error(
      "The isolated V2 PostgreSQL test service is not running or did not resolve to one safe container id",
    );
  }
  return ids[0]!;
}
