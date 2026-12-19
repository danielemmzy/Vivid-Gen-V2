import { expect, test } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { isolatedPostgresContainer } from "./test-db-container";

const projectId = process.env.E2E_EDITOR_PROJECT_ID;
const email = process.env.E2E_EDITOR_EMAIL;
const password = process.env.E2E_EDITOR_PASSWORD;
const dbContainer = isolatedPostgresContainer();
const enabled = Boolean(projectId && email && password);
const generationId = "gen_e2e_detail_rename";

test.skip(!enabled, "Set the isolated editor fixture variables to run the generation detail journey.");
test.setTimeout(120_000);

function sql(query: string): string[][] {
  const output = execFileSync("docker", ["exec", dbContainer, "psql", "-U", "postgres", "-d", "vividgen", "-t", "-A", "-F", "|", "-c", query], { encoding: "utf8" });
  return output.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).map((line) => line.split("|"));
}

function firstRow(query: string): string[] {
  return sql(query)[0] ?? [];
}

async function signIn(request: import("@playwright/test").APIRequestContext, origin: string) {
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

test("renaming a terminal generation updates the page and persists", async ({ page, context, baseURL }) => {
  const origin = baseURL ?? "http://127.0.0.1:13001";
  await signIn(context.request, origin);
  const [userId = ""] = firstRow(`select user_id from core.project where id = '${projectId}'`);
  expect(userId).not.toBe("");

  sql(`delete from core.generation where id = '${generationId}' and user_id = '${userId}'`);
  sql(`insert into core.generation (
      id, user_id, title, type, status, model_id,
      estimated_provider_cost_usd, credits_reserved, credits_charged,
      retry_count, attempted_model_ids, created_at, updated_at
    ) values (
      '${generationId}', '${userId}', 'E2E generation before rename',
      'text_to_image', 'failed', 'wan-2.2-ti2v-5b-i2v',
      0, 0, 0, 0, '[]'::json, now(), now()
    )`);

  try {
    await page.goto(`/generations/${generationId}`);
    const titleButton = page.getByRole("button", { name: "E2E generation before rename" });
    await expect(titleButton).toBeVisible();
    await titleButton.click();
    await page.getByRole("textbox").fill("E2E generation after rename");
    await page.getByRole("button", { name: "Save" }).click();
    await expect(page.getByRole("button", { name: "E2E generation after rename" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("button", { name: "E2E generation after rename" })).toBeVisible();
    expect(firstRow(`select title from core.generation where id = '${generationId}' and user_id = '${userId}'`)[0]).toBe("E2E generation after rename");
  } finally {
    sql(`delete from core.generation where id = '${generationId}' and user_id = '${userId}'`);
  }
});
