import { expect, test } from "@playwright/test";
import type { APIRequestContext } from "@playwright/test";
import { isolatedPostgresContainer } from "./test-db-container";
import { runFixtureQuery } from "./test-database";

/**
 * Stored-file trash lifecycle through the real UI, backend and database.
 *
 * Fixture rows use the `stored_e2e_trash_*` namespace so cleanup can never
 * touch real work. Gated like the editor suite:
 *   PLAYWRIGHT_E2E=1 npm run test:e2e
 */
const projectId = process.env.E2E_EDITOR_PROJECT_ID;
const email = process.env.E2E_EDITOR_EMAIL;
const password = process.env.E2E_EDITOR_PASSWORD;
const dbContainer = isolatedPostgresContainer();
const enabled = Boolean(projectId && email && password);
const fixtureProjectId = projectId ?? "";

test.skip(
  !enabled,
  "Set E2E_EDITOR_PROJECT_ID, E2E_EDITOR_EMAIL, and E2E_EDITOR_PASSWORD to run the trash journey.",
);

test.setTimeout(120_000);

function sql(query: string, values: Record<string, string> = {}): string[][] {
  return runFixtureQuery(query, values, process.env, dbContainer);
}

function firstRow(query: string, values: Record<string, string> = {}): string[] {
  return sql(query, values)[0] ?? [];
}

async function signIn(request: APIRequestContext, origin: string) {
  let last = "";
  for (let attempt = 0; attempt < 4; attempt += 1) {
    const response = await request.post(`${origin}/api/auth/sign-in/email`, {
      data: { email, password },
      headers: { Origin: origin },
    });
    if (response.ok()) return;
    last = `${response.status()} ${await response.text()}`;
    await new Promise((resolve) => setTimeout(resolve, 2_000));
  }
  throw new Error(`sign-in failed: ${last}`);
}

const FIXTURE_KEY = "generations/e2e-trash-fixture/clip.mp4";

function cleanup(userId: string) {
  sql(
    "delete from core.stored_file where user_id = :'user_id' and id like 'stored_e2e_trash_%'",
    { user_id: userId },
  );
}

test("a saved file can be trashed, restored and leaves the active list", async ({
  page,
  context,
  baseURL,
}) => {
  const origin = baseURL ?? "http://127.0.0.1:13001";
  await signIn(context.request, origin);

  const [userId = ""] = firstRow(
    "select user_id from core.project where id = :'project_id'",
    { project_id: fixtureProjectId },
  );
  expect(userId).not.toBe("");
  cleanup(userId);

  sql(
    `insert into core.stored_file (
        id, user_id, project_id, storage_key, category, source_record_type,
        source_record_id, content_type, size_bytes, size_verified_at,
        status, metadata_json, created_at, updated_at
     ) values (
        'stored_e2e_trash_1', :'user_id', :'project_id',
        :'storage_key', 'generated', 'generation', 'gen_e2e_trash_fixture',
        'video/mp4', 2048, now(), 'available',
        '{"file_name":"E2E trash clip.mp4"}'::json, now(), now()
     )`,
    { user_id: userId, project_id: fixtureProjectId, storage_key: FIXTURE_KEY },
  );

  try {
    await page.goto("/storage");
    await expect(page.getByRole("heading", { name: "Saved files" })).toBeVisible();

    const row = page.getByRole("listitem").filter({ hasText: "E2E trash clip.mp4" });
    await expect(row).toBeVisible();
    await row.getByRole("button", { name: "Move E2E trash clip.mp4 to trash" }).click();

    // Gone from the active list as soon as the transition is persisted.
    await expect(row).toHaveCount(0);
    const [status = ""] = firstRow(
      "select status from core.stored_file where id = 'stored_e2e_trash_1'",
    );
    expect(status).toBe("trashed");

    await page.getByRole("tab", { name: "Trash" }).click();
    const trashed = page.getByRole("listitem").filter({ hasText: "E2E trash clip.mp4" });
    await expect(trashed).toBeVisible();
    await expect(trashed).toContainText("Restorable until");

    await trashed.getByRole("button", { name: "Restore E2E trash clip.mp4" }).click();
    await expect(trashed).toHaveCount(0);
    const [restoredStatus = ""] = firstRow(
      "select status from core.stored_file where id = 'stored_e2e_trash_1'",
    );
    expect(restoredStatus).toBe("available");
  } finally {
    cleanup(userId);
  }
});
