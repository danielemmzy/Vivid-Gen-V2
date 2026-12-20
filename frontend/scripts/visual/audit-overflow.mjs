#!/usr/bin/env node
/**
 * Responsive overflow audit for the approved launch artifacts.
 *
 * Loads every launch route at its reference viewport and reports any horizontal
 * overflow (`scrollWidth > clientWidth`), which the approved frames never show.
 * Also reports the widest overflowing element so a fix has a target.
 *
 * Usage:
 *   node scripts/visual/audit-overflow.mjs \
 *     --base-url http://127.0.0.1:3001 \
 *     --session-state /tmp/vgv/storage-state.json \
 *     --fixtures /tmp/vgv/fixtures.json \
 *     --out docs/audits/evidence/stitch-visual/<run-id>
 */

import { chromium } from "playwright";
import { readFile, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { LAUNCH_ARTIFACTS } from "./stitch-inventory.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, "../../..");

function parseArgs(argv) {
  const args = {};
  for (let index = 0; index < argv.length; index += 1) {
    const current = argv[index];
    if (!current.startsWith("--")) continue;
    const value = argv[index + 1];
    args[current.slice(2)] = value && !value.startsWith("--") ? value : true;
    if (value && !value.startsWith("--")) index += 1;
  }
  return args;
}

const args = parseArgs(process.argv.slice(2));
const baseUrl = args["base-url"] ?? "http://127.0.0.1:3001";
const outDir = resolve(repoRoot, args.out ?? "docs/audits/evidence/stitch-visual/latest");
const fixtures = JSON.parse(await readFile(resolve(args.fixtures), "utf8"));
const storageState = JSON.parse(await readFile(resolve(args["session-state"]), "utf8"));

const browser = await chromium.launch();
const results = [];

for (const artifact of LAUNCH_ARTIFACTS) {
  const route = artifact.route.replace(/\{(\w+)\}/g, (match, key) => String(fixtures[key]));
  const context = await browser.newContext({
    viewport: artifact.viewport,
    deviceScaleFactor: 1,
    colorScheme: "dark",
    reducedMotion: "reduce",
    storageState,
  });
  const page = await context.newPage();
  const entry = { id: artifact.id, route, viewport: artifact.viewport };
  try {
    await page.goto(`${baseUrl}${route}`, { waitUntil: "networkidle", timeout: 90_000 });
    const measured = await page.evaluate(() => {
      const root = document.documentElement;
      const limit = root.clientWidth;
      let widest = null;
      for (const element of Array.from(document.querySelectorAll("body *"))) {
        const rect = element.getBoundingClientRect();
        if (rect.width <= 0) continue;
        const overhang = Math.round(rect.right - limit);
        if (overhang > 0 && (!widest || overhang > widest.overhang)) {
          widest = {
            overhang,
            tag: element.tagName.toLowerCase(),
            className: String(element.className ?? "").slice(0, 120),
          };
        }
      }
      return {
        scrollWidth: root.scrollWidth,
        clientWidth: limit,
        overflow: Math.max(0, root.scrollWidth - limit),
        widest,
      };
    });
    Object.assign(entry, measured);
  } catch (error) {
    entry.error = String(error?.message ?? error).slice(0, 300);
  }
  await context.close();
  results.push(entry);
  process.stdout.write(
    `${entry.id}: ${entry.error ? "error" : `overflow=${entry.overflow}`}\n`,
  );
}

await browser.close();
const overflowing = results.filter((item) => (item.overflow ?? 0) > 0);
await writeFile(
  join(outDir, "overflow.json"),
  `${JSON.stringify(
    {
      kind: "vividgen-responsive-overflow-audit",
      checkedAt: new Date().toISOString(),
      baseUrl,
      checked: results.length,
      overflowing: overflowing.length,
      results,
    },
    null,
    2,
  )}\n`,
);
process.stdout.write(
  `\nchecked ${results.length} routes, ${overflowing.length} with horizontal overflow\n`,
);
