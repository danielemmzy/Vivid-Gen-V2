import { execFileSync } from "node:child_process";
import { isolatedPostgresContainer } from "./test-db-container.ts";

/**
 * Scoped, fail-closed SQL fixture access for the isolated V2 test runtime.
 *
 * Every fixture statement runs as the dedicated non-admin `vividgen_app` role
 * against `vividgen_p0_test` and re-verifies the live database, role, cluster
 * identity and non-superuser status inside the same psql session before the
 * caller's statement executes. Values are passed as psql variables (`-v`) and
 * referenced with `:'name'`; they are never interpolated into SQL text.
 */
type FixtureEnv = Record<string, string | undefined>;

const DATABASE = "vividgen_p0_test";
const ROLE = "vividgen_app";
const VARIABLE_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;
const RESERVED_VARIABLES = new Set(["expected_cluster_name"]);
const CONTAINER_ID = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
// psql meta-commands such as \!, \copy, \i, \gexec or \watch are never allowed
// in fixture SQL text.
const UNSAFE_META_COMMAND = /\\[A-Za-z!?.]/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type FixtureQueryPlan = {
  input: string;
  args: string[];
};

export function fixtureQueryPlan(
  query: string,
  values: Record<string, string>,
  env: FixtureEnv = process.env,
  container: string = isolatedPostgresContainer(),
): FixtureQueryPlan {
  if (env.APP_ENV !== "test") {
    throw new Error("refusing fixture SQL outside APP_ENV=test");
  }
  if (env.VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED !== "true") {
    throw new Error("refusing fixture SQL without isolated external effects disabled");
  }
  const instanceId = env.VIVIDGEN_TEST_INSTANCE_ID;
  if (
    !instanceId ||
    !UUID.test(instanceId) ||
    env.VIVIDGEN_EXPECTED_TEST_INSTANCE_ID !== instanceId
  ) {
    throw new Error("refusing fixture SQL without a matching isolated test instance identity");
  }
  if (typeof container !== "string" || !CONTAINER_ID.test(container)) {
    throw new Error("refusing fixture SQL without a verified isolated database container");
  }
  if (typeof query !== "string" || !query.trim()) {
    throw new Error("fixture query must not be empty");
  }
  if (UNSAFE_META_COMMAND.test(query)) {
    throw new Error("refusing psql meta-command in fixture query");
  }

  const args = [
    "exec",
    "-i",
    container,
    "psql",
    "-X",
    "-U",
    ROLE,
    "-d",
    DATABASE,
    "-v",
    "ON_ERROR_STOP=1",
    "-q",
    "-t",
    "-A",
    "-F",
    "|",
    "-v",
    `expected_cluster_name=vividgen-test-${instanceId}`,
  ];
  for (const [name, value] of Object.entries(values)) {
    if (!VARIABLE_NAME.test(name) || RESERVED_VARIABLES.has(name)) {
      throw new Error(`refusing unsafe fixture variable name: ${name}`);
    }
    if (typeof value !== "string" || value.includes("\0")) {
      throw new Error(`refusing invalid fixture value for variable: ${name}`);
    }
    args.push("-v", `${name}=${value}`);
  }

  const input = [
    "\\set QUIET on",
    "SELECT CASE WHEN (",
    `    current_database() = '${DATABASE}'`,
    `    AND current_user = '${ROLE}'`,
    "    AND coalesce(current_setting('cluster_name', true), '') = :'expected_cluster_name'",
    "    AND NOT coalesce(",
    "      (SELECT rolsuper FROM pg_roles WHERE rolname = current_user), true",
    "    )",
    ") THEN 'true' ELSE 'false' END AS identity_verified \\gset",
    "\\if :identity_verified",
    // Only after the live non-admin identity is verified, establish the same
    // session-scoped system context the backend uses for system sessions,
    // without emitting a result row that would corrupt fixture output parsing.
    // This never bypasses RLS on any other database and remains DML-only.
    "SELECT set_config('app.is_system_context', 'true', false) AS fixture_context \\gset",
    query,
    "\\else",
    "DO $vividgen_fixture$ BEGIN",
    "  RAISE EXCEPTION 'refusing fixture query: isolated database identity not verified';",
    "END $vividgen_fixture$;",
    "\\endif",
  ].join("\n");

  return { input, args };
}

export function runFixtureQuery(
  query: string,
  values: Record<string, string> = {},
  env: FixtureEnv = process.env,
  container?: string,
): string[][] {
  const plan = fixtureQueryPlan(query, values, env, container);
  const output = execFileSync("docker", plan.args, {
    input: plan.input,
    encoding: "utf8",
    timeout: 30_000,
  });
  return output
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => line.split("|"));
}
