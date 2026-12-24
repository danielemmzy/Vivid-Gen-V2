import { isolatedPostgresContainer } from "./test-db-container";
import { runFixtureQuery } from "./test-database";

import { expect, test } from "@playwright/test";
import type { APIRequestContext, Page } from "@playwright/test";

/**
 * Phase 3-4 editor journey against a local seeded project.
 *
 * A completed project with two shots and a completed master is seeded outside
 * this file (see the E2E fixture command in the completion report). Rendering
 * is real: the preview and master workers run actual backend code. The stored
 * S3 keys do not resolve to media, so a real-media success render is not
 * exercised; the failure-isolation path is.
 *
 * Gated so `npm run test:e2e` never assumes a seeded project:
 *   E2E_EDITOR_PROJECT_ID=... E2E_EDITOR_EMAIL=... E2E_EDITOR_PASSWORD=...
 *   PLAYWRIGHT_BASE_URL=http://127.0.0.1:13001 npm run test:e2e
 */
const projectId = process.env.E2E_EDITOR_PROJECT_ID;
const email = process.env.E2E_EDITOR_EMAIL;
const password = process.env.E2E_EDITOR_PASSWORD;
const dbContainer = isolatedPostgresContainer();
const enabled = Boolean(projectId && email && password);
const fixtureProjectId = projectId ?? "";

test.skip(
  !enabled,
  "Set E2E_EDITOR_PROJECT_ID, E2E_EDITOR_EMAIL, and E2E_EDITOR_PASSWORD to run the editor journey.",
);

test.describe.configure({ mode: "serial" });
// Real preview and master renders are queued on the ARQ worker; let each test
// wait for the worker's terminal state instead of the 30 s default.
test.setTimeout(300_000);

function sql(
  query: string,
  values: Record<string, string> = {},
): string[][] {
  return runFixtureQuery(
    query,
    { project_id: fixtureProjectId, ...values },
    process.env,
    dbContainer,
  );
}

function firstRow(
  query: string,
  values: Record<string, string> = {},
): string[] {
  const row = sql(query, values)[0];
  if (!row) throw new Error("fixture query returned no rows");
  return row;
}

function scalar(
  query: string,
  values: Record<string, string> = {},
): string {
  const value = firstRow(query, values)[0];
  if (value === undefined) throw new Error("fixture query returned no value");
  return value;
}

function projectSnapshot() {
  const row = firstRow(
    `select status, coalesce(output_s3_key, ''), coalesce(rendered_render_job_id, ''), coalesce(rendered_revision::text, ''), coalesce((select credits::text from auth.user where id = (select user_id from core.project where id = :'project_id')), '') from core.project where id = :'project_id'`,
  );
  const [status = "", outputKey = "", renderedJobId = "", renderedRevision = "", credits = ""] = row;
  return { status, outputKey, renderedJobId, renderedRevision, credits };
}

async function waitForSavedBeyond(page: Page, previous: number) {
  const status = page.getByTestId("editor-save-status");
  await expect
    .poll(
      async () => {
        const text = await status.innerText();
        const match = /rev (\d+)/.exec(text);
        return {
          saved: text.includes("All changes saved"),
          revision: match ? Number(match[1]) : -1,
        };
      },
      { timeout: 20_000 },
    )
    .toMatchObject({ saved: true });
  await expect
    .poll(
      async () => {
        const text = await status.innerText();
        const match = /rev (\d+)/.exec(text);
        return match ? Number(match[1]) : -1;
      },
      { timeout: 20_000 },
    )
    .toBeGreaterThan(previous);
}

async function signIn(
  request: APIRequestContext,
  origin: string,
) {
  // Better Auth rate-limits /sign-in/email per window. The suite signs in once
  // per test, so a burst can legitimately answer 429; retrying briefly keeps
  // that infrastructure detail from failing an editor assertion.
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

test.beforeEach(async ({ context, baseURL }) => {
  await signIn(context.request, baseURL ?? "http://127.0.0.1:13001");
});

test("overview is default and Edit opens the generated video", async ({ page }) => {
  await page.goto(`/projects/${projectId}`);
  await expect(page.getByRole("heading", { name: "E2E editor project" })).toBeVisible();
  // The storyboard overview is the default project view; the editor is
  // reached through the Timeline tab of the same workspace.
  await expect(page.locator(".studio-workspace-tab.is-active")).toHaveText("Storyboard");
  await expect(page.getByTestId("editor-workspace")).toHaveCount(0);
  // The Overview tab plays the generated master before any editing starts.
  await expect(page.locator("video[controls]")).toBeVisible();

  await page.getByRole("link", { name: "Timeline", exact: true }).click();

  await expect(page).toHaveURL(new RegExp(`/projects/${projectId}\\?view=edit`));
  await expect(page.getByTestId("editor-workspace")).toBeVisible();
  await expect(page.getByTestId("timeline-panel")).toBeVisible();
  await expect(page.locator('[data-testid^="timeline-clip-"]')).toHaveCount(2);
  await expect(page.getByTestId("editor-save-status")).toContainText("All changes saved");
  // The revision readout lives in the editor header subtitle, not the save pill.
  await expect(page.getByText(/Timeline · \d+ clips? · rev 0/)).toBeVisible();

  // The seeded master rendered the current revision, so the current export is
  // offered instead of a stale one.
  await expect(page.getByTestId("editor-download")).toBeVisible();
});

test("edits autosave and survive a reload", async ({ page }) => {
  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();
  await expect(page.locator('[data-testid^="timeline-clip-"]')).toHaveCount(2);

  const before = Number(
    (/rev (\d+)/.exec(await page.getByTestId("editor-save-status").innerText()) ?? [])[1] ?? 0,
  );

  const firstClip = page.locator('[data-testid^="timeline-clip-"]').first();
  await firstClip.click();
  const titleInput = page.locator("#clip-title");
  await expect(titleInput).toBeVisible();
  await titleInput.fill("Opening shot edited");
  await waitForSavedBeyond(page, before);

  const textSection = page.locator('section[aria-label="Text and captions"]');
  await textSection.getByRole("button", { name: "Add", exact: true }).click();
  const textInput = page.locator("#text-content");
  await expect(textInput).toBeVisible();
  await textInput.fill("Launch day");

  await expect
    .poll(
      async () => {
        const text = await page.getByTestId("editor-save-status").innerText();
        return text.includes("All changes saved");
      },
      { timeout: 20_000 },
    )
    .toBe(true);
  await expect(page.getByTestId("preview-canvas").getByText("Launch day")).toBeVisible();

  const savedText = await page.getByTestId("editor-save-status").innerText();
  const savedRevision = Number((/rev (\d+)/.exec(savedText) ?? [])[1] ?? -1);
  expect(savedRevision).toBeGreaterThan(before);

  await page.reload();
  await expect(page.getByTestId("editor-workspace")).toBeVisible();
  await expect(page.locator('[data-testid^="timeline-clip-"]')).toHaveCount(2);
  await page.locator('[data-testid^="timeline-clip-"]').first().click();
  await expect(page.locator("#clip-title")).toHaveValue("Opening shot edited");
  await expect(page.locator('section[aria-label="Text and captions"]')).toContainText("Launch day");
  await expect(page.getByTestId("editor-save-status")).toContainText(`rev ${savedRevision}`);
});

test("preview render reports real status and never changes the master", async ({ page }) => {
  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();

  const before = projectSnapshot();
  const masterJobsBefore = Number(
    scalar(
      `select count(*) from core.render_job where project_id = :'project_id' and render_purpose = 'master'`,
    ),
  );
  const previewJobsBefore = Number(
    scalar(
      `select count(*) from core.render_job where project_id = :'project_id' and render_purpose = 'preview'`,
    ),
  );

  await page.getByRole("button", { name: /Preview render \(420p\)/ }).click();

  const terminal = page.getByTestId("preview-complete").or(page.getByTestId("preview-failed"));
  await expect(terminal).toBeVisible({ timeout: 240_000 });

  // This environment has no usable real media at the stored keys, so the
  // renderer's failure is the expected honest outcome. If storage ever has the
  // objects, the completion branch is equally valid.
  if (await page.getByTestId("preview-failed").isVisible()) {
    await expect(page.getByTestId("preview-failed")).toContainText("Preview failed");
    // A storage problem is reported as a classified sentence, not as "media
    // missing" and not as raw botocore text. Which sentence depends on the
    // credential's actual access: the current media identity can list these
    // keys, so an absent object reports "no longer available", while a denied
    // read reports "denied access". Both are honest; neither leaks the SDK.
    await expect(page.getByTestId("preview-failed")).toContainText(
      /Object storage denied access|no longer available in object storage|not ready to render/,
    );
    await expect(page.getByTestId("preview-failed")).not.toContainText(
      "An error occurred (403)",
    );
  }

  const preview = scalar(
    `select status from core.render_job where project_id = :'project_id' and render_purpose = 'preview' order by created_at desc limit 1`,
  );
  const [latestPreviewError = ""] = firstRow(
    `select coalesce(error, '') from core.render_job where project_id = :'project_id' and render_purpose = 'preview' order by created_at desc limit 1`,
  );
  expect(["completed", "failed"]).toContain(preview);
  if (preview === "failed") {
    expect(latestPreviewError).not.toMatch(/An error occurred \(\d{3}\)/);
    expect(latestPreviewError.length).toBeGreaterThan(0);
  }

  const after = projectSnapshot();
  expect(after).toEqual(before);
  expect(
    Number(
      scalar(
        `select count(*) from core.render_job where project_id = :'project_id' and render_purpose = 'master'`,
      ),
    ),
  ).toBe(masterJobsBefore);
  expect(
    Number(
      scalar(
        `select count(*) from core.render_job where project_id = :'project_id' and render_purpose = 'preview'`,
      ),
    ),
  ).toBe(previewJobsBefore + 1);
  await expect(page.getByTestId("project-video-download")).toBeVisible();

  // The job id is restored from sessionStorage after a reload; the panel must
  // show that job's real terminal state, not a fresh empty preview.
  await page.reload();
  await expect(page.getByTestId("editor-workspace")).toBeVisible();
  await expect(terminal).toBeVisible({ timeout: 30_000 });
});

test("the built-in catalog lists images, filters locally, and keeps sounds out of the overlay picker", async ({
  page,
}) => {
  const [userId = ""] = firstRow(`select user_id from core.project where id = :'project_id'`);
  sql(
    `delete from core.asset where project_id = :'project_id' and s3_key like :'upload_prefix'`,
    { upload_prefix: `uploads/${userId}/e2e/%` },
  );

  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();

  const library = page.getByTestId("asset-library");
  await expect(library).toBeVisible();

  // The shipped catalog is the 38-asset starter pack: 33 visuals here plus 5
  // sounds that belong to the Audio panel.
  await expect(
    library.getByRole("button", { name: "Insert Minimal border" }),
  ).toBeVisible({ timeout: 20_000 });
  await expect(library.getByText("33 available · 5 sounds")).toBeVisible();
  await expect(library.getByTestId("asset-library-empty")).toHaveCount(0);
  // A catalog sound must never be offered as an image overlay: the server
  // rejects a `music_sfx` asset in `assetLayers`.
  await expect(library.getByRole("button", { name: /Insert Whoosh/ })).toHaveCount(0);

  // Search is local over the one unfiltered load, so the Audio panel's sound
  // list stays complete while this panel is narrowed.
  await library.getByLabel("Search assets").fill("frame");
  await expect(library.getByRole("button", { name: "Insert Minimal border" })).toBeVisible();
  await expect(library.getByRole("button", { name: "Insert New badge" })).toHaveCount(0);
  await expect(library.getByTestId("asset-library-sounds-hint")).toBeVisible();

  await library.getByLabel("Search assets").fill("nothing-matches-this");
  await expect(library.getByTestId("asset-library-no-matches")).toBeVisible();

  await library.getByLabel("Search assets").fill("");
  await library.getByRole("button", { name: /^Frames/ }).click();
  await expect(library.locator("li")).toHaveCount(4);
  await expect(library.getByRole("button", { name: "Insert Minimal border" })).toBeVisible();
  await expect(library.getByRole("button", { name: "Insert New badge" })).toHaveCount(0);
  await library.getByRole("button", { name: "All", exact: true }).click();
  await expect(library.getByRole("button", { name: "Insert New badge" })).toBeVisible();

  await library.getByRole("tab", { name: "Your images" }).click();
  await expect(library.getByText("No overlay images yet.")).toBeVisible();

  // The picker only advertises PNG/JPG/WebP; a GIF chosen through it must be
  // refused before any upload request is attempted.
  await library.locator("#overlay-image-upload").setInputFiles({
    name: "animated.gif",
    mimeType: "image/gif",
    buffer: Buffer.from("GIF89a", "ascii"),
  });
  await expect(library.getByRole("alert")).toContainText(
    "Choose a PNG, JPG, or WebP image.",
  );
});

test("a title plate inserts with a paired, editable text layer", async ({ page }) => {
  // Start from a clean text/overlay stack so the counts below are about this
  // insert and not about whatever a previous test left behind.
  sql(
    `update core.project
        set metadata_json = jsonb_set(
              jsonb_set(metadata_json::jsonb, '{editor_timeline,assetLayers}', '[]'::jsonb),
              '{editor_timeline,textLayers}', '[]'::jsonb)::json
      where id = :'project_id'`,
  );

  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();

  const library = page.getByTestId("asset-library");
  await library.getByLabel("Search assets").fill("lower third");
  await library.getByRole("button", { name: "Insert Lower third · gradient" }).click();

  // The plate is a blank band, so it only makes sense with the text layer the
  // manifest's `text_slot` describes. Both appear at the playhead.
  await expect(
    page.getByTestId("preview-canvas").locator('[data-testid^="asset-overlay-"]'),
  ).toHaveCount(1);
  await expect(page.getByTestId("preview-canvas").getByText("Your title here")).toBeVisible();

  // The text layer is selected, so the inspector opens on its copy and the
  // slot's position/size presets are already applied.
  await expect(page.locator("#text-content")).toHaveValue("Your title here");
  await expect(page.locator("#text-position")).toHaveValue("bottom_left");

  await page.locator("#text-content").fill("Season two");
  await expect(page.getByTestId("preview-canvas").getByText("Season two")).toBeVisible();

  // Saving is the real gate: the backend revalidates the `lib_*` plate id.
  await expect
    .poll(
      async () => (await page.getByTestId("editor-save-status").innerText()).includes("All changes saved"),
      { timeout: 20_000 },
    )
    .toBe(true);
  await expect(page.getByTestId("editor-save-status")).not.toContainText("could not");
});

test("a catalog sound becomes an audio track, not an image overlay", async ({ page }) => {
  // Clear both stacks: the title-plate test above leaves an image layer behind,
  // and this test's "not an image overlay" assertion is about the SFX insert,
  // not about a neighbour's overlay.
  sql(
    `update core.project
        set metadata_json = jsonb_set(
              jsonb_set(metadata_json::jsonb, '{editor_timeline,audioLayers}', '[]'::jsonb),
              '{editor_timeline,assetLayers}', '[]'::jsonb
            )::json
      where id = :'project_id'`,
  );

  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();

  const audio = page.locator('section[aria-label="Audio"]');
  await expect(audio.getByTestId("catalog-sounds")).toBeVisible({ timeout: 20_000 });
  await expect(audio.getByTestId("catalog-sounds")).toContainText("Whoosh");
  await expect(audio.getByTestId("catalog-sounds")).toContainText("1.20 s");
  await expect(audio.getByText("0 tracks")).toBeVisible();

  await audio.getByRole("button", { name: "Add Whoosh sound effect" }).click();

  await expect(audio.getByText("1 track", { exact: true })).toBeVisible();
  await expect(audio.getByText("Timeline tracks")).toBeVisible();
  // A catalog id is resolved by the backend, so it must not be reported as an
  // uploaded file that went missing.
  await expect(audio).not.toContainText("file unavailable");
  // And it must not have landed in the image-overlay stack.
  await expect(
    page.getByTestId("preview-canvas").locator('[data-testid^="asset-overlay-"]'),
  ).toHaveCount(0);

  await expect
    .poll(
      async () => (await page.getByTestId("editor-save-status").innerText()).includes("All changes saved"),
      { timeout: 20_000 },
    )
    .toBe(true);

  // The reference persists as the manifest id, never as an object key.
  const stored = scalar(
    `select metadata_json::jsonb #>> '{editor_timeline,audioLayers,0,assetId}' from core.project where id = :'project_id'`,
  );
  expect(stored).toBe("lib_sfx_whoosh_01");
});

test("image overlays insert, edit, reorder, persist, and remove", async ({ page }) => {
  const [userId = ""] = firstRow(
    `select user_id from core.project where id = :'project_id'`,
  );
  const overlayFiles = ["e2e-overlay-a.png", "e2e-overlay-b.png"];
  sql(
    `delete from core.asset where project_id = :'project_id' and s3_key like :'upload_prefix'`,
    { upload_prefix: `uploads/${userId}/e2e/%` },
  );
  // Start from a clean overlay stack so a previous failed attempt cannot skew
  // the counts this test asserts on.
  sql(
    `update core.project
        set metadata_json = jsonb_set(metadata_json::jsonb, '{editor_timeline,assetLayers}', '[]'::jsonb)::json
      where id = :'project_id'`,
  );
  for (const [index, fileName] of overlayFiles.entries()) {
    sql(
      `insert into core.asset (id, project_id, user_id, type, source, s3_key, mime_type, asset_metadata)
       values (:'asset_id', :'project_id', :'user_id', 'image', 'upload',
               :'s3_key', 'image/png', :'asset_metadata'::jsonb)`,
      {
        asset_id: `asset_e2e_overlay_${index}`,
        user_id: userId,
        s3_key: `uploads/${userId}/e2e/${fileName}`,
        asset_metadata: JSON.stringify({ file_name: fileName }),
      },
    );
  }

  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();

  const library = page.getByTestId("asset-library");
  await library.getByRole("tab", { name: "Your images" }).click();
  await library.getByRole("button", { name: "Insert e2e-overlay-a.png as an overlay" }).click();
  await expect(page.getByTestId("preview-canvas").locator('[data-testid^="asset-overlay-"]')).toHaveCount(1);

  // The inserted overlay is selected and editable in the inspector.
  await expect(
    page.getByRole("heading", { name: "Image overlay", exact: true }),
  ).toBeVisible();
  await page.locator("#asset-position").selectOption("top_left");
  await page.locator("#asset-size").selectOption("lg");
  await page.locator("#asset-start").fill("1");
  await page.locator("#asset-opacity").evaluate((element) => {
    const input = element as HTMLInputElement;
    // React tracks the previous value, so assign through the native setter and
    // dispatch the same input event a pointer drag would.
    Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    )?.set?.call(input, "0.5");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await expect(page.getByText("Opacity — 50%")).toBeVisible();
  // Moving the overlay to 1 s hides it at the 0 s playhead.
  await expect(page.getByTestId("preview-canvas").locator('[data-testid^="asset-overlay-"]')).toHaveCount(0);

  // Insert a second overlay and bring the first one forward in the draw order.
  await library.getByRole("button", { name: "Insert e2e-overlay-b.png as an overlay" }).click();
  const overlayList = page.locator('section[aria-label="Image overlays"]');
  await expect(overlayList).toContainText("2 layers");
  await page.locator("#asset-start").fill("0");
  await overlayList.getByRole("button", { name: /1\. e2e-overlay-a\.png/ }).click();
  await page.getByRole("button", { name: "Bring overlay forward" }).click();

  await expect
    .poll(
      async () => {
        const text = await page.getByTestId("editor-save-status").innerText();
        return text.includes("All changes saved");
      },
      { timeout: 20_000 },
    )
    .toBe(true);

  await page.reload();
  await expect(page.getByTestId("editor-workspace")).toBeVisible();
  await overlayList.getByRole("button", { name: /e2e-overlay-a\.png/ }).first().click();
  await expect(page.locator("#asset-position")).toHaveValue("top_left");
  await expect(page.locator("#asset-size")).toHaveValue("lg");
  await expect(page.locator("#asset-start")).toHaveValue("1");
  await expect(page.getByText("Opacity — 50%")).toBeVisible();

  // Removing overlays is a real deletion; the preview and stored document agree.
  await page.getByRole("button", { name: "Remove overlay", exact: true }).click();
  await expect(overlayList).toContainText("1 layer");
  await overlayList.getByRole("button", { name: "Remove overlay 1", exact: true }).click();
  await expect(overlayList).toContainText("0 layers");
  await expect(page.getByTestId("preview-canvas").locator('[data-testid^="asset-overlay-"]')).toHaveCount(0);

  await expect
    .poll(
      async () => {
        const text = await page.getByTestId("editor-save-status").innerText();
        return text.includes("All changes saved");
      },
      { timeout: 20_000 },
    )
    .toBe(true);

  const [stored] = firstRow(
    `select coalesce((metadata_json -> 'editor_timeline' -> 'assetLayers')::text, '[]') from core.project where id = :'project_id'`,
  );
  expect(JSON.parse(stored ?? "[]")).toEqual([]);

  sql(
    `delete from core.asset where id in ('asset_e2e_overlay_0', 'asset_e2e_overlay_1') and project_id = :'project_id'`,
  );
});

test("editor remains usable at tablet and phone widths with reduced motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const viewport of [
    { width: 768, height: 1024 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto(`/projects/${projectId}?view=edit`);
    await expect(page.getByTestId("editor-workspace")).toBeVisible();
    await expect(page.getByTestId("asset-library")).toBeVisible();
    await expect(page.getByTestId("preview-canvas")).toBeVisible();
    await expect(page.getByTestId("timeline-panel")).toBeVisible();

    // The page itself must not scroll sideways; dense panels scroll internally.
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, `horizontal overflow at ${viewport.width}px`).toBeLessThanOrEqual(1);

    // Reduced motion must not hide the save status or block interaction.
    await page.getByRole("tab", { name: "Your images" }).click();
    await expect(page.getByTestId("editor-save-status")).toContainText("All changes saved");
  }
});

test("a failed master render keeps the previous video and status", async ({ page }) => {
  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();

  const before = projectSnapshot();
  expect(before.status).toBe("ready");
  expect(before.outputKey).not.toBe("");
  expect(before.renderedJobId).not.toBe("");

  // Make the next render fail inside the worker's real try/except while every
  // production task stays satisfied, so the request is accepted and the
  // failure is the renderer's, not a client-side block.
  const productionId = scalar(
    `select current_production_id from core.project where id = :'project_id'`,
  );
  sql(
    `update core.production_task set shot_id = null, output_json = '{}'::json where production_id = :'production_id' and type = 'scene'`,
    { production_id: productionId },
  );

  await page.getByRole("button", { name: /Re-render edited video/ }).click();
  await expect(page.getByTestId("master-failed")).toBeVisible({ timeout: 240_000 });
  await expect(page.getByTestId("master-failed")).toContainText("not ready to render");
  await expect(page.getByText(/previous video was preserved/i)).toBeVisible();
  await expect(page.getByTestId("project-video-download")).toBeVisible();
  await expect(page.getByTestId("editor-download")).toHaveCount(0);
  await expect(page.getByTestId("export-disabled")).toBeVisible();

  const after = projectSnapshot();
  expect(after).toEqual(before);

  const [latestStatus = "", latestError = ""] = firstRow(
    `select status, coalesce(error, '') from core.render_job where project_id = :'project_id' and render_purpose = 'master' order by created_at desc limit 1`,
  );
  expect(latestStatus).toBe("failed");
  expect(latestError).toContain("not ready to render");
  expect(
    scalar(
      `select status from core.render_job where id = :'render_job_id' and project_id = :'project_id'`,
      { render_job_id: before.renderedJobId },
    ),
  ).toBe("completed");
});

test("brand kit music is referenced by kit, validated by the server, and removable", async ({
  page,
}) => {
  // The catalog-sound test above leaves its SFX in the timeline; start from an
  // empty audio stack so the length assertion below is about this insert.
  sql(
    `update core.project
        set metadata_json = jsonb_set(metadata_json::jsonb, '{editor_timeline,audioLayers}', '[]'::jsonb)::json
      where id = :'project_id'`,
  );

  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();

  const audio = page.locator('section[aria-label="Audio"]');
  await expect(audio.getByText("Brand kit music")).toBeVisible();

  // The fixture kit owns a default music track, so it is offerable. Kits
  // without one are filtered out before they can produce a layer the save
  // endpoint would reject.
  await audio.getByRole("button", { name: "Add E2E brand kit music" }).click();

  const tracks = audio.getByText("Timeline tracks");
  await expect(tracks).toBeVisible();
  await expect(audio).toContainText("E2E brand kit");
  // Stored as a reference, never as an object key.
  await expect(audio).not.toContainText("library/brand/e2e-bed.mp3");

  await expect
    .poll(
      async () =>
        (await page.getByTestId("editor-save-status").innerText()).includes(
          "All changes saved",
        ),
      { timeout: 20_000 },
    )
    .toBe(true);

  const [stored = "[]"] = firstRow(
    `select coalesce((metadata_json -> 'editor_timeline' -> 'audioLayers')::text, '[]') from core.project where id = :'project_id'`,
  );
  const layers = JSON.parse(stored) as Array<Record<string, unknown>>;
  expect(layers).toHaveLength(1);
  expect(layers[0]).toMatchObject({
    assetId: "brandkit:brand_e2e_fixture:music",
    source: "brand_kit",
    kind: "music",
    loop: true,
  });

  // Survives the round trip through the API's timeline normaliser.
  await page.reload();
  await expect(page.getByTestId("editor-workspace")).toBeVisible();
  await expect(page.locator('section[aria-label="Audio"]')).toContainText("E2E brand kit");

  await page.getByRole("button", { name: "Remove audio track" }).click();
  await expect(page.locator('section[aria-label="Audio"]')).not.toContainText("Timeline tracks");
  await expect
    .poll(
      async () =>
        (await page.getByTestId("editor-save-status").innerText()).includes(
          "All changes saved",
        ),
      { timeout: 20_000 },
    )
    .toBe(true);
});

test("paid regeneration remains unavailable until an approved quote contract exists", async ({ page }) => {
  await page.goto(`/projects/${projectId}?view=edit`);
  await expect(page.getByTestId("editor-workspace")).toBeVisible();
  await page.locator('[data-testid^="timeline-clip-"]').first().click();

  const generationsBefore = Number(
    scalar(`select count(*) from core.generation where project_id = :'project_id'`),
  );
  const creditsBefore = scalar(
    `select credits::text from auth.user where id = (select user_id from core.project where id = :'project_id')`,
  );

  await expect(page.getByRole("button", { name: "Regenerate", exact: true })).toHaveCount(0);
  await expect(page.getByText(/New clip attempts are paused until Vivid can issue and lock a confirmed credit quote/)).toBeVisible();

  expect(
    Number(scalar(`select count(*) from core.generation where project_id = :'project_id'`)),
  ).toBe(generationsBefore);
  expect(
    scalar(
      `select credits::text from auth.user where id = (select user_id from core.project where id = :'project_id')`,
    ),
  ).toBe(creditsBefore);
});

test("two editing contexts cannot silently overwrite each other", async ({
  page,
  context,
  browser,
  baseURL,
}) => {
  const origin = baseURL ?? "http://127.0.0.1:13001";
  // Reuse the session `beforeEach` already created rather than signing in
  // again: a second sign-in inside the same rate-limit window would fail this
  // test for a reason that has nothing to do with editing.
  const second = await browser.newContext({
    baseURL: origin,
    storageState: await context.storageState(),
  });

  try {
    const pageA = page;
    const pageB = await second.newPage();

    await pageA.goto(`/projects/${projectId}?view=edit`);
    await pageB.goto(`/projects/${projectId}?view=edit`);
    await expect(pageA.getByTestId("editor-workspace")).toBeVisible();
    await expect(pageB.getByTestId("editor-workspace")).toBeVisible();

    // Hold B's server-action calls so its save is still in flight (carrying the
    // old base revision) when A's save lands. This is the real race a second
    // tab hits, made deterministic instead of timing-dependent.
    let release: (() => void) | undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await second.route("**/*", async (route) => {
      if (route.request().method() === "POST" && route.request().headers()["next-action"]) {
        await gate;
      }
      await route.continue();
    });

    const before = Number(
      (/rev (\d+)/.exec(await pageA.getByTestId("editor-save-status").innerText()) ?? [])[1] ?? 0,
    );

    await pageA.locator('[data-testid^="timeline-clip-"]').first().click();
    await pageA.locator("#clip-title").fill("Saved by the first editor");
    await waitForSavedBeyond(pageA, before);

    await pageB.locator('[data-testid^="timeline-clip-"]').first().click();
    await pageB.locator("#clip-title").fill("Attempted by the second editor");

    // B's save is now blocked mid-flight; A's revision is already committed.
    release?.();

    const banner = pageB.getByTestId("editor-conflict");
    await expect(banner).toBeVisible({ timeout: 30_000 });
    await expect(banner).toContainText("This project changed in another session");
    await expect(banner).toContainText("Your edits are still here");

    // The stale write was refused: the stored timeline is A's, not B's.
    const [storedTitle = ""] = firstRow(
      `select coalesce(metadata_json -> 'editor_timeline' -> 'clips' -> 0 ->> 'title', '') from core.project where id = :'project_id'`,
    );
    expect(storedTitle).toBe("Saved by the first editor");
    const [storedRevision = ""] = firstRow(
      `select coalesce(metadata_json -> 'editor_timeline' ->> 'revision', '') from core.project where id = :'project_id'`,
    );
    expect(Number(storedRevision)).toBe(before + 1);

    // "Load latest" adopts the newer document instead of force-saving over it.
    await banner.getByRole("button", { name: "Load latest" }).click();
    await expect(banner).toHaveCount(0);
    await expect(pageB.locator("#clip-title")).toHaveValue("Saved by the first editor");
    await expect(pageB.getByTestId("editor-save-status")).toContainText(
      `rev ${before + 1}`,
    );
  } finally {
    // `page`/`context` belong to the Playwright fixture and close themselves.
    await second.close();
  }
});
