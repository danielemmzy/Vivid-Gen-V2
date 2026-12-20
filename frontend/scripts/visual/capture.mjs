#!/usr/bin/env node
/**
 * Capture the real V2 application at the approved Stitch reference viewports.
 *
 * This is a *capture* tool, not an acceptance tool. It drives a running V2
 * frontend with a real authenticated session, writes one PNG per launch
 * artifact plus a manifest recording the exact source SHA, viewport, route and
 * application state, and never mutates application data beyond opening read
 * views and one dialog.
 *
 * Usage:
 *   node scripts/visual/capture.mjs \
 *     --base-url http://127.0.0.1:3001 \
 *     --session-state /tmp/vgv/storage-state.json \
 *     --fixtures /tmp/vgv/fixtures.json \
 *     --out docs/audits/evidence/stitch-visual/<run-id> \
 *     [--only studio_dashboard,projects_library_1]
 */

import { chromium } from "playwright";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { LAUNCH_ARTIFACTS, REFERENCE_ROOT } from "./stitch-inventory.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, "../../..");

function parseArgs(argv) {
  const args = {};
  for (let index = 0; index < argv.length; index += 1) {
    const token = argv.at(index) ?? "";
    if (!token.startsWith("--")) continue;
    const key = token.slice(2);
    const value = argv[index + 1];
    if (value === undefined || value.startsWith("--")) {
      args[key] = true;
      continue;
    }
    args[key] = value;
    index += 1;
  }
  return args;
}

const args = parseArgs(process.argv.slice(2));
const baseUrl = args["base-url"] ?? "http://127.0.0.1:3001";
const outDir = resolve(
  repoRoot,
  args.out ?? "docs/audits/evidence/stitch-visual/latest",
);
const fixtures = args.fixtures
  ? JSON.parse(await readFile(resolve(args.fixtures), "utf8"))
  : {};
const only = args.only ? new Set(String(args.only).split(",")) : null;
const storageState = args["session-state"]
  ? JSON.parse(await readFile(resolve(args["session-state"]), "utf8"))
  : undefined;

function sourceSha() {
  try {
    return execFileSync("git", ["rev-parse", "HEAD"], {
      cwd: repoRoot,
      encoding: "utf8",
    }).trim();
  } catch {
    return "unknown";
  }
}

function dirtyTree() {
  try {
    const status = execFileSync("git", ["status", "--porcelain"], {
      cwd: repoRoot,
      encoding: "utf8",
    }).trim();
    return status.length > 0;
  } catch {
    return null;
  }
}

function fillTemplate(text) {
  return text.replace(/\{(\w+)\}/g, (match, key) => {
    const value = fixtures[key];
    if (value === undefined) {
      throw new Error(`fixture "${key}" is required by route but was not provided`);
    }
    return String(value);
  });
}

/** Deterministic capture: freeze motion and transient surfaces. */
const FREEZE_CSS = `
  *, *::before, *::after {
    animation-duration: 0s !important;
    animation-delay: 0s !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0s !important;
    transition-delay: 0s !important;
    caret-color: transparent !important;
  }
  html { scroll-behavior: auto !important; }
`;

async function prepareState(page, artifact, entry) {
  const state = artifact.state;
  if (state === "editor-open") {
    const trigger = page.getByRole("button", { name: /edit/i }).first();
    await trigger.waitFor({ state: "visible", timeout: 20_000 });
    await trigger.click();
    await page.waitForTimeout(400);
  }
  if (state === "no-results" || artifact.route.includes("?")) {
    await page.waitForTimeout(400);
  }
  // A capture is only evidence of the state it claims. These assertions fail
  // the capture instead of silently publishing a different screen (e.g. an
  // empty account photographed as a "no matching projects" state).
  if (state === "no-results") {
    await page
      .getByText("No projects match those filters.", { exact: false })
      .first()
      .waitFor({ state: "visible", timeout: 20_000 });
    const emptyAccountCopy = page.getByText("No production projects yet");
    entry.stateVerified = (await emptyAccountCopy.count()) === 0;
    if (!entry.stateVerified) {
      throw new Error(
        "no-results capture rendered the empty-account state; the fixture must own projects",
      );
    }
  }
  if (artifact.state === "empty" && artifact.route.startsWith("/projects")) {
    await page
      .getByText("No production projects yet", { exact: false })
      .first()
      .waitFor({ state: "visible", timeout: 20_000 });
    entry.stateVerified = true;
  }
}

async function main() {
  const sha = sourceSha();
  const isDirty = dirtyTree();
  const runDir = outDir;
  await mkdir(join(runDir, "app"), { recursive: true });
  await mkdir(join(runDir, "reference"), { recursive: true });

  const browser = await chromium.launch({
    args: ["--force-color-profile=srgb", "--font-render-hinting=none"],
  });

  const manifest = {
    kind: "vividgen-stitch-visual-capture",
    capturedAt: new Date().toISOString(),
    sourceSha: sha,
    workingTreeDirty: isDirty,
    baseUrl,
    referenceRoot: REFERENCE_ROOT,
    deviceScaleFactor: 1,
    colorScheme: "dark",
    artifacts: [],
  };

  const targets = LAUNCH_ARTIFACTS.filter(
    (artifact) => !only || only.has(artifact.id),
  );

  for (const artifact of targets) {
    const entry = {
      id: artifact.id,
      route: fillTemplate(artifact.route),
      viewport: artifact.viewport,
      state: artifact.state,
      mobile: Boolean(artifact.mobile),
      blocked: artifact.blocked ?? null,
      referencePng: `${REFERENCE_ROOT}/${artifact.id}/screen.png`,
      appPng: `app/${artifact.id}.png`,
      errors: [],
    };

    const context = await browser.newContext({
      viewport: artifact.viewport,
      deviceScaleFactor: 1,
      colorScheme: "dark",
      reducedMotion: "reduce",
      ...(storageState ? { storageState } : {}),
    });
    const page = await context.newPage();
    page.on("pageerror", (error) => entry.errors.push(`pageerror: ${error.message}`));
    page.on("console", (message) => {
      if (message.type() === "error") {
        entry.errors.push(`console: ${message.text().slice(0, 400)}`);
      }
    });

    try {
      let response = await page.goto(`${baseUrl}${entry.route}`, {
        waitUntil: "domcontentloaded",
        timeout: 60_000,
      });
      // A development server can serve a partially written chunk while it is
      // recompiling; that is a capture-integrity failure, not a product defect.
      // Retry once and record that it happened.
      if (entry.errors.some((message) => /Loading chunk|ERR_INCOMPLETE_CHUNKED_ENCODING/.test(message))) {
        entry.retriedForChunkError = true;
        entry.errors.length = 0;
        response = await page.goto(`${baseUrl}${entry.route}`, {
          waitUntil: "domcontentloaded",
          timeout: 60_000,
        });
      }
      entry.httpStatus = response?.status() ?? null;
      await page.addStyleTag({ content: FREEZE_CSS });
      await page.evaluate(async () => {
        await document.fonts?.ready;
        for (const image of Array.from(document.images)) {
          if (!image.complete) {
            await new Promise((done) => {
              image.addEventListener("load", done, { once: true });
              image.addEventListener("error", done, { once: true });
            });
          }
        }
      });
      await prepareState(page, artifact, entry);
      await page.waitForLoadState("networkidle", { timeout: 20_000 }).catch(() => {});
      await page.waitForTimeout(600);
      await page.screenshot({
        path: join(runDir, entry.appPng),
        fullPage: false,
        animations: "disabled",
      });
      entry.fullPagePng = `app/${artifact.id}.full.png`;
      await page.screenshot({
        path: join(runDir, entry.fullPagePng),
        fullPage: true,
        animations: "disabled",
      });
      entry.captured = true;
    } catch (error) {
      entry.captured = false;
      entry.failure = String(error?.message ?? error).slice(0, 800);
    } finally {
      await context.close();
    }

    manifest.artifacts.push(entry);
    process.stdout.write(
      `${entry.captured ? "captured" : "FAILED  "} ${artifact.id} ${entry.route}\n`,
    );
  }

  await browser.close();
  await writeFile(
    join(runDir, "capture-manifest.json"),
    `${JSON.stringify(manifest, null, 2)}\n`,
  );
  const digest = createHash("sha256")
    .update(JSON.stringify(manifest.artifacts))
    .digest("hex")
    .slice(0, 16);
  process.stdout.write(`\nmanifest: ${join(runDir, "capture-manifest.json")} (${digest})\n`);
}

await main();
