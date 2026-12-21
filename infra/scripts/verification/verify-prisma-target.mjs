#!/usr/bin/env node
/**
 * Prisma target authority.
 *
 * The Prisma connection is NOT the Alembic connection: Prisma reads
 * `DATABASE_URL` in the frontend container (frontend/prisma/schema.prisma
 * declares `url = env("DATABASE_URL")`). This verifier runs in that same
 * container and refuses unless the effective URL, the live server identity and
 * the run marker all match the authorised migration target.
 *
 * Exit codes: 0 authorised, 1 refused.
 */
// The generated client lives where prisma/schema.prisma points it
// (`output = "../generated/prisma"`), so that is tried first; `@prisma/client` is
// only a fallback for a default layout. Nothing is installed at deploy time.
const clientCandidates = ["../generated/prisma/index.js", "@prisma/client"];
let PrismaClient;
const failures = [];
for (const candidate of clientCandidates) {
  try {
    ({ PrismaClient } = await import(candidate));
    break;
  } catch (error) {
    failures.push(`${candidate}: ${error.message.split("\n")[0]}`);
  }
}
if (!PrismaClient) {
  console.error(
    `PRISMA CLIENT UNAVAILABLE: no generated client could be loaded (${failures.join("; ")}). ` +
      "Run the verifier inside the frontend image with the generated client present.",
  );
  process.exit(1);
}

function fail(message) {
  console.error(`PRISMA TARGET REFUSED: ${message}`);
  process.exit(1);
}

const env = process.env;
for (const key of [
  "APP_ENV",
  "MIGRATION_TARGET_ENV",
  "POSTGRES_DB",
  "POSTGRES_APP_USER",
  "MIGRATION_TARGET_INSTANCE_ID",
  "DATABASE_URL",
]) {
  if (!env[key]) fail(`${key} is required`);
}

if (env.APP_ENV !== env.MIGRATION_TARGET_ENV) {
  fail(
    `APP_ENV ${env.APP_ENV} is not the authorised migration environment ${env.MIGRATION_TARGET_ENV}`,
  );
}

let url;
try {
  url = new URL(env.DATABASE_URL);
} catch {
  fail("DATABASE_URL is not a parseable URL");
}
const urlDatabase = decodeURIComponent(url.pathname.replace(/^\//, ""));
if (urlDatabase !== env.POSTGRES_DB) {
  fail(`effective database ${urlDatabase} != authorised ${env.POSTGRES_DB}`);
}
if (decodeURIComponent(url.username) !== env.POSTGRES_APP_USER) {
  fail(
    `effective role ${decodeURIComponent(url.username)} != authorised ${env.POSTGRES_APP_USER}`,
  );
}
if (!["postgres", "127.0.0.1", "localhost"].includes(url.hostname)) {
  fail(`effective host ${url.hostname} is not the compose data network`);
}

const prisma = new PrismaClient();
try {
  const [identity] = await prisma.$queryRaw`
    SELECT current_database() AS database, current_user AS role_name
  `;
  if (
    identity.database !== env.POSTGRES_DB ||
    identity.role_name !== env.POSTGRES_APP_USER
  ) {
    fail(
      `server reports ${identity.database}/${identity.role_name}, expected ${env.POSTGRES_DB}/${env.POSTGRES_APP_USER}`,
    );
  }
  const markerRows = await prisma.$queryRaw`
    SELECT instance_id FROM public.migration_target_marker LIMIT 1
  `;
  const marker = markerRows[0] ? markerRows[0].instance_id : null;
  if (marker !== env.MIGRATION_TARGET_INSTANCE_ID) {
    fail(
      `server marker ${marker} does not match ${env.MIGRATION_TARGET_INSTANCE_ID}`,
    );
  }
  console.log(
    `PRISMA TARGET OK: env=${env.MIGRATION_TARGET_ENV} instance=${env.MIGRATION_TARGET_INSTANCE_ID} database=${env.POSTGRES_DB} role=${env.POSTGRES_APP_USER}`,
  );
  process.exit(0);
} catch (error) {
  fail(`live identity check failed: ${error.message}`);
}
