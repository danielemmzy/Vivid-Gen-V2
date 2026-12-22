import { execFileSync } from "node:child_process";

const CONTAINER_ID = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Resolve only the PostgreSQL container from THIS run's isolated test Compose
 * project. Use Docker's Compose and run labels instead of `docker compose ps`
 * so this helper never needs the generated runtime credentials in the host
 * process and cannot resolve a foreign run's database.
 */
export function isolatedPostgresContainer(): string {
  const instanceId = process.env.VIVIDGEN_TEST_INSTANCE_ID;
  const project = process.env.VIVIDGEN_TEST_COMPOSE_PROJECT;
  if (!instanceId || !UUID.test(instanceId)) {
    throw new Error("The isolated V2 PostgreSQL helper requires a canonical run instance id");
  }
  if (project !== `vividgen-accept-${instanceId}`) {
    throw new Error("The isolated V2 PostgreSQL helper requires the run-specific Compose project");
  }
  const output = execFileSync(
    "docker",
    [
      "ps",
      "-q",
      "--filter",
      `label=com.docker.compose.project=${project}`,
      "--filter",
      "label=com.docker.compose.service=test-postgres",
      "--filter",
      `label=vividgen.acceptance.run=${instanceId}`,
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
