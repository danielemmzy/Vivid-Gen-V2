import { expect, test } from "@playwright/test";
import type { APIRequestContext } from "@playwright/test";
import { isolatedPostgresContainer } from "./test-db-container";
import { runFixtureQuery } from "./test-database";

/**
 * Generations library paging, against the real backend and database.
 *
 * The fixture is the same namespaced editor user, but the rows are a separate
 * `gen_e2e_page_*` namespace so cleanup can never touch real work. Gated like
 * the editor suite:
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
  "Set E2E_EDITOR_PROJECT_ID, E2E_EDITOR_EMAIL, and E2E_EDITOR_PASSWORD to run the library journey.",
);

test.setTimeout(120_000);

function sql(query: string, values: Record<string, string> = {}): string[][] {
  return runFixtureQuery(query, values, process.env, dbContainer);
}

function firstRow(query: string, values: Record<string, string> = {}): string[] {
  return sql(query, values)[0] ?? [];
}

const PAGE_TOTAL = 55;

async function signIn(
  request: APIRequestContext,
  origin: string,
) {
  // Better Auth rate-limits /sign-in/email per window; a whole suite signs in
  // once per test, so back off across the window instead of failing the test
  // on an infrastructure 429.
  let last = "";
  const backoffMs = [1_000, 2_000, 4_000, 8_000, 16_000, 32_000];
  for (const wait of backoffMs) {
    const response = await request.post(`${origin}/api/auth/sign-in/email`, {
      data: { email, password },
      headers: { Origin: origin },
    });
    if (response.ok()) return;
    last = `${response.status()} ${await response.text()}`;
    if (response.status() !== 429) break;
    await new Promise((resolve) => setTimeout(resolve, wait));
  }
  throw new Error(`sign-in failed: ${last}`);
}

function cleanup(userId: string) {
  sql(
    "delete from core.generation where user_id = :'user_id' and id like 'gen_e2e_page_%'",
    { user_id: userId },
  );
}

function cleanupProjects(userId: string) {
  sql(
    "delete from core.project where user_id = :'user_id' and id like 'proj_e2e_page_%'",
    { user_id: userId },
  );
}

test("the generation library loads older pages and keeps filters honest", async ({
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
  const totalBefore = Number(
    firstRow(
      "select count(*) from core.generation where user_id = :'user_id'",
      { user_id: userId },
    )[0],
  );

  // Future timestamps make these rows deterministically newer than the seeded
  // fixture, so the first page is a stable slice of this namespace.
  sql(
    `insert into core.generation (
        id, user_id, title, type, status, model_id,
        estimated_provider_cost_usd, credits_reserved, credits_charged,
        retry_count, attempted_model_ids, created_at, updated_at
     )
     select
        'gen_e2e_page_' || lpad(i::text, 2, '0'),
        :'user_id',
        'E2E paged generation ' || lpad(i::text, 2, '0'),
        'text_to_image', 'completed', 'wan-2.2-ti2v-5b-i2v',
        0, 0, 0, 0, '[]'::json,
        now() + interval '1 hour' - (i || ' seconds')::interval,
        now()
     from generate_series(0, ${PAGE_TOTAL - 1}) as i`,
    { user_id: userId },
  );

  const expectedTotal = totalBefore + PAGE_TOTAL;

  try {
    await page.goto("/generations");
    await expect(
      page.getByRole("heading", { name: "Generations" }),
    ).toBeVisible();

    const cards = page.locator('a[href^="/generations/"]');
    const loadMore = page.getByRole("button", {
      name: "Load older generations",
    });

    await expect(cards).toHaveCount(Math.min(50, expectedTotal));
    await expect(loadMore).toBeVisible();

    let loaded = await cards.count();
    for (let attempt = 0; attempt < 6; attempt += 1) {
      if (!(await loadMore.isVisible())) break;
      await loadMore.click();
      await expect
        .poll(() => cards.count(), { timeout: 20_000 })
        .toBeGreaterThan(loaded);
      loaded = await cards.count();
    }

    await expect(cards).toHaveCount(expectedTotal);
    await expect(loadMore).toHaveCount(0);

    // Filters apply to the loaded documents, and the empty state says so
    // instead of claiming the library is empty.
    const search = page.getByLabel("Search generations");
    const searchButton = page.getByRole("button", { name: "Search", exact: true });
    await search.fill("E2E paged generation 54");
    await searchButton.click();
    await expect(cards).toHaveCount(1);
    await expect(page.getByText("E2E paged generation 54")).toBeVisible();

    await search.fill("no such generation title xyz");
    await searchButton.click();
    await expect(cards).toHaveCount(0);
    await expect(page.getByText("No generations match your filters")).toBeVisible();
  } finally {
    cleanup(userId);
  }
});

test("the project library loads older pages without hiding the cap", async ({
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

  cleanupProjects(userId);
  const totalBefore = Number(
    firstRow(
      "select count(*) from core.project where user_id = :'user_id'",
      { user_id: userId },
    )[0],
  );

  // Future timestamps make these rows deterministically newer than the seeded
  // fixture, so the first page is a stable slice of this namespace.
  sql(
    `insert into core.project (
        id, user_id, title, description, status, aspect_ratio, resolution,
        created_at, updated_at
     )
     select
        'proj_e2e_page_' || lpad(i::text, 2, '0'),
        :'user_id',
        'E2E paged project ' || lpad(i::text, 2, '0'),
        'Paging fixture',
        'draft', '16:9', '1080p',
        now() + interval '1 hour' - (i || ' seconds')::interval,
        now()
     from generate_series(0, ${PAGE_TOTAL - 1}) as i`,
    { user_id: userId },
  );

  const expectedTotal = totalBefore + PAGE_TOTAL;

  try {
    await page.goto("/projects");
    await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();

    const cards = page.locator('a[href^="/projects/"]');
    const loadMore = page.getByRole("button", {
      name: "Load older projects",
    });

    await expect(cards).toHaveCount(Math.min(50, expectedTotal));
    await expect(loadMore).toBeVisible();

    let loaded = await cards.count();
    for (let attempt = 0; attempt < 6; attempt += 1) {
      if (!(await loadMore.isVisible())) break;
      await loadMore.click();
      await expect
        .poll(() => cards.count(), { timeout: 20_000 })
        .toBeGreaterThan(loaded);
      loaded = await cards.count();
    }

    await expect(cards).toHaveCount(expectedTotal);
    await expect(loadMore).toHaveCount(0);

    const search = page.getByLabel("Search projects");
    const searchButton = page.getByRole("button", { name: "Search", exact: true });
    await search.fill("E2E paged project 54");
    await searchButton.click();
    await expect(cards).toHaveCount(1);
    await expect(page.getByText("E2E paged project 54")).toBeVisible();

    await search.fill("no such project title xyz");
    await searchButton.click();
    await expect(cards).toHaveCount(0);
    await expect(page.getByText("No projects match those filters.")).toBeVisible();
  } finally {
    cleanupProjects(userId);
  }
});

test("login loads the workspace and sidebar navigation reaches each studio section", async ({
  page,
  context,
  baseURL,
}) => {
  const origin = baseURL ?? "http://127.0.0.1:13001";
  await signIn(context.request, origin);

  await page.goto("/dashboard");
  await expect(page.getByRole("heading", { name: "Create something vivid." })).toBeVisible();
  await expect(page.getByText("Active production sessions")).toBeVisible();
  await expect(page.getByText("Recent generations")).toBeVisible();

  const nav = [
    { link: "Projects", heading: "Projects library", path: "/projects" },
    { link: "Generations", heading: "Generations", path: "/generations" },
    { link: "Credits", heading: "Credits & billing", path: "/credits" },
  ];

  for (const { link, heading, path } of nav) {
    await page.getByRole("link", { name: link, exact: true }).first().click();
    await page.waitForURL(`**${path}`);
    // The library heading carries a live count, so its accessible name is a
    // superset of the title.
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  }
});

test("core pages render real punctuation instead of escape sequences", async ({
  page,
  context,
  baseURL,
}) => {
  const origin = baseURL ?? "http://127.0.0.1:13001";
  await signIn(context.request, origin);

  const pages: Array<{ path: string; heading: string }> = [
    { path: "/credits", heading: "Credits & billing" },
    { path: "/create/youtube", heading: "YouTube" },
    { path: "/create/shorts", heading: "Video → Shorts" },
    { path: "/create/text-to-image", heading: "Text → Image" },
    { path: "/create/podcast", heading: "Podcast → Video" },
  ];

  for (const { path, heading } of pages) {
    await page.goto(path);
    // A `\uXXXX` written as JSX text renders literally, which is how these
    // pages used to ship "Video \u2192 Shorts" to users.
    await expect(page.locator("body")).not.toContainText(/\\u[0-9a-fA-F]{4}/);
    await expect(
      page.getByRole("heading", { name: heading }),
    ).toBeVisible();
  }

  // The credits page used to show a literal "\u2248" and "\u00b7" in the
  // balance and ledger rows.
  await page.goto("/credits");
  await expect(page.getByText("Available credits")).toBeVisible();
  await expect(page.locator("body")).toContainText(
    "Every charge and refund is recorded in the ledger below.",
  );
});

test("a project can be renamed from its page and the change persists", async ({
  page,
  context,
  baseURL,
}) => {
  const origin = baseURL ?? "http://127.0.0.1:13001";
  await signIn(context.request, origin);

  function restoreFixtureTitle() {
    sql("update core.project set title = 'E2E editor project' where id = :'project_id'", {
      project_id: fixtureProjectId,
    });
  }

  try {
    await page.goto(`/projects/${projectId}`);
    await expect(
      page.getByRole("heading", { name: "E2E editor project" }),
    ).toBeVisible();

    await page.getByRole("button", { name: "Rename project" }).click();
    const dialog = page.getByRole("dialog");
    await expect(
      dialog.getByRole("heading", { name: "Rename project" }),
    ).toBeVisible();

    const titleInput = dialog.getByLabel("Title");
    await titleInput.fill("E2E renamed project");
    await dialog.getByRole("button", { name: "Save changes" }).click();

    await expect(page.getByText("Project updated")).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "E2E renamed project" }),
    ).toBeVisible();

    // Reload so this proves the row changed, not just the client state.
    await page.reload();
    await expect(
      page.getByRole("heading", { name: "E2E renamed project" }),
    ).toBeVisible();

    const [storedTitle = ""] = firstRow(
      "select title from core.project where id = :'project_id'",
      { project_id: fixtureProjectId },
    );
    expect(storedTitle).toBe("E2E renamed project");
  } finally {
    restoreFixtureTitle();
  }
});
