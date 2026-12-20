#!/usr/bin/env node
/**
 * Seeds the fixture the editor browser tests need, or removes it again.
 *
 *   node --experimental-strip-types e2e/seed-editor.mjs
 *   node --experimental-strip-types e2e/seed-editor.mjs --clean
 *
 * The fixture is deliberately namespaced (`e2e_editor_*`, `proj_e2e_editor_*`,
 * `brand_e2e_*`) so cleanup can never touch a real user's projects.
 *
 * Every statement runs through the scoped, identity-verified fixture helper:
 * the non-admin `vividgen_app` role against `vividgen_p0_test`, with values
 * passed as psql variables rather than interpolated into SQL text.
 *
 * Why this exists instead of the sign-up API: sign-up sends a verification
 * email through SES, which is real outbound mail. This writes the same rows
 * better-auth would, using better-auth's own scrypt parameters
 * (`N=16384, r=16, p=1, dkLen=64`, hex salt passed as the UTF-8 salt string),
 * so the seeded user can sign in through the real auth endpoint.
 *
 * Prints the three environment variables `e2e/editor.spec.ts` gates on.
 */
import { execFileSync } from "node:child_process";
import { randomBytes, scryptSync } from "node:crypto";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { runFixtureQuery } from "./test-database.ts";
import { isolatedPostgresContainer } from "./test-db-container.ts";

if (!process.env.VIVIDGEN_TEST_INSTANCE_ID) {
  throw new Error("Seeding requires the Vivid-Gen isolated test instance identity");
}
const PYTHON =
  process.env.VIVIDGEN_TEST_PYTHON ?? (process.platform === "win32" ? "python" : "python3");
const verifier = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../backend/scripts/verify_isolated_test_runtime.py",
);
execFileSync(PYTHON, [verifier], {
  env: process.env,
  stdio: "pipe",
  timeout: 30_000,
});
const DB_CONTAINER = isolatedPostgresContainer();

const EMAIL = "e2e.editor@example.test";
const PASSWORD = "e2e-editor-pass-2026";
const USER_ID = "e2e_editor_user_fixture";
const PROJECT_ID = "proj_e2e_editor_fixture";
const KIT_ID = "brand_e2e_fixture";
const CLEAN = process.argv.includes("--clean");

/** better-auth/dist/crypto/password.mjs, reproduced byte for byte. */
function hashPassword(password) {
  const salt = randomBytes(16).toString("hex");
  const key = scryptSync(password.normalize("NFKC"), salt, 64, {
    N: 16384,
    r: 16,
    p: 1,
    maxmem: 128 * 16384 * 16 * 2,
  }).toString("hex");
  return `${salt}:${key}`;
}

const VALUES = {
  user_id: USER_ID,
  project_id: PROJECT_ID,
  kit_id: KIT_ID,
  email: EMAIL,
  password_hash: hashPassword(PASSWORD),
};

function sql(statement) {
  const rows = runFixtureQuery(statement, VALUES, process.env, DB_CONTAINER);
  return rows.map((row) => row.join("|")).join("\n").trim();
}

// Order matters: children first, so a re-seed is safe and cleanup is total.
const DELETE_FIXTURE = `
delete from core.render_job       where project_id = :'project_id';
delete from core.production_plan  where project_id = :'project_id';
delete from core.production_task  where project_id = :'project_id';
delete from core.production       where project_id = :'project_id';
delete from core.asset            where project_id = :'project_id';
delete from core.shot             where project_id = :'project_id';
delete from core.generation       where project_id = :'project_id';
delete from core.project          where id = :'project_id';
delete from core.brand_kit        where id = :'kit_id';
delete from auth.session          where "userId" = :'user_id';
delete from auth.account          where "userId" = :'user_id';
delete from auth.user             where id = :'user_id';
`;

if (CLEAN) {
  sql(`begin; ${DELETE_FIXTURE} commit;`);
  console.log("Removed the editor E2E fixture.");
  process.exit(0);
}

const SEED = `
begin;
${DELETE_FIXTURE}

insert into auth.user (id, name, email, "emailVerified", "createdAt", "updatedAt", credits)
values (:'user_id', 'E2E Editor User', :'email', true, now(), now(), 100);

insert into auth.account (id, "accountId", "providerId", "userId", password, "createdAt", "updatedAt")
values ('e2e_editor_account_fixture', :'user_id', 'credential', :'user_id', :'password_hash', now(), now());

insert into core.project (
  id, user_id, title, status, aspect_ratio, resolution, output_s3_key,
  output_duration_seconds, metadata_json, rendered_revision, created_at, updated_at
) values (
  :'project_id', :'user_id', 'E2E editor project', 'ready', '16:9', '1080p',
  'generations/' || :'user_id' || '/gen_e2e_master.mp4', 10, '{}'::json, 0, now(), now()
);

insert into core.shot (
  id, project_id, order_index, scene_number, status, prompt, duration_seconds,
  character_ids, generation_history, model_id, created_at, updated_at
) values
  ('shot_e2e_1', :'project_id', 0, 1, 'completed', 'Opening shot', 5,
   '[]'::json, '[]'::json, 'wan-2.2-ti2v-5b-i2v', now(), now()),
  ('shot_e2e_2', :'project_id', 1, 2, 'completed', 'Closing shot', 5,
   '[]'::json, '[]'::json, 'wan-2.2-ti2v-5b-i2v', now(), now());

insert into core.generation (
  id, user_id, type, status, model_id, estimated_provider_cost_usd,
  duration_seconds, resolution, aspect_ratio, project_id, shot_id,
  output_s3_key, credits_charged, completed_at, created_at, updated_at
) values
  ('gen_e2e_shot_1', :'user_id', 'image_to_video', 'completed', 'wan-2.2-ti2v-5b-i2v',
   0, 5, '1080p', '16:9', :'project_id', 'shot_e2e_1',
   'generations/' || :'user_id' || '/gen_e2e_shot_1.mp4', 0, now(), now(), now()),
  ('gen_e2e_shot_2', :'user_id', 'image_to_video', 'completed', 'wan-2.2-ti2v-5b-i2v',
   0, 5, '1080p', '16:9', :'project_id', 'shot_e2e_2',
   'generations/' || :'user_id' || '/gen_e2e_shot_2.mp4', 0, now(), now(), now());

-- shot.generation_id and generation.shot_id point at each other, so the
-- second half of the link is applied after both rows exist.
update core.shot set generation_id = 'gen_e2e_shot_1' where id = 'shot_e2e_1';
update core.shot set generation_id = 'gen_e2e_shot_2' where id = 'shot_e2e_2';

insert into core.production (id, project_id, user_id, status, planning_status, execution_status, production_type, plan_version, created_at, updated_at)
values ('prod_e2e_fixture', :'project_id', :'user_id', 'completed', 'completed', 'completed', 'movie', 1, now(), now());

-- The render pipeline loads the approved plan before it builds a manifest, so
-- a fixture without one can only ever fail as "no approved plan".
insert into core.production_plan (id, production_id, project_id, user_id, version, status, plan_json, approved_at, created_at, updated_at)
values (
  'plan_e2e_fixture', 'prod_e2e_fixture', :'project_id', :'user_id', 1, 'approved',
  '{"project_type": "video", "title": "E2E editor project", "duration_seconds": 10,
    "aspect_ratio": "16:9", "resolution": "1080p",
    "scenes": [
      {"scene_number": 1, "duration_seconds": 5, "purpose": "hook", "visual_prompt": "Opening shot"},
      {"scene_number": 2, "duration_seconds": 5, "purpose": "cta", "visual_prompt": "Closing shot"}
    ]}'::json,
  now(), now(), now()
);

insert into core.production_task (id, project_id, user_id, production_id, type, scene_number, shot_id, status, output_json, created_at, updated_at)
values
  ('task_e2e_scene_1', :'project_id', :'user_id', 'prod_e2e_fixture', 'scene', 1, 'shot_e2e_1', 'completed', '{}'::json, now(), now()),
  ('task_e2e_scene_2', :'project_id', :'user_id', 'prod_e2e_fixture', 'scene', 2, 'shot_e2e_2', 'completed', '{}'::json, now(), now()),
  -- The re-render endpoint refuses a production with no render task, so the
  -- fixture carries one in its completed state.
  ('task_e2e_render', :'project_id', :'user_id', 'prod_e2e_fixture', 'render', null, null, 'completed', '{}'::json, now(), now());

-- A completed master at revision 0, so the editor offers "Download edited
-- video" for the current revision instead of a stale one.
insert into core.render_job (
  id, project_id, user_id, production_id, status, progress_percent, render_purpose,
  timeline_revision, output_s3_key, duration_seconds, shot_versions_json,
  completed_at, created_at, updated_at
) values (
  'job_e2e_master', :'project_id', :'user_id', 'prod_e2e_fixture', 'completed', 100,
  'master', 0, 'generations/' || :'user_id' || '/gen_e2e_master.mp4', 10,
  '{"shot_e2e_1": "gen_e2e_shot_1", "shot_e2e_2": "gen_e2e_shot_2"}'::json,
  now(), now(), now()
);

update core.project
   set current_production_id = 'prod_e2e_fixture',
       rendered_render_job_id = 'job_e2e_master',
       rendered_revision = 0
 where id = :'project_id';

insert into core.brand_kit (id, user_id, name, default_music_s3_key, caption_style, created_at, updated_at)
values (:'kit_id', :'user_id', 'E2E brand kit', 'library/brand/e2e-bed.mp3', 'minimal', now(), now());

commit;
`;

sql(SEED);

console.log("Editor E2E fixture ready.\n");
console.log(`$env:E2E_EDITOR_PROJECT_ID = '${PROJECT_ID}'`);
console.log(`$env:E2E_EDITOR_EMAIL      = '${EMAIL}'`);
console.log(`$env:E2E_EDITOR_PASSWORD   = '${PASSWORD}'`);
