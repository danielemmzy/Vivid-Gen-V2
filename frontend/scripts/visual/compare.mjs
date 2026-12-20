#!/usr/bin/env node
/**
 * Compare captured application screenshots against the approved Stitch frames.
 *
 * Produces, per launch artifact: side-by-side, 50% overlay, absolute-difference
 * image, per-channel difference metrics and the difference bounding box. Nothing
 * here declares acceptance — it reports measurements for independent review.
 *
 * Usage:
 *   node scripts/visual/compare.mjs \
 *     --run docs/audits/evidence/stitch-visual/<run-id>
 */

import { readFile, writeFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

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
const runDir = resolve(repoRoot, args.run ?? "docs/audits/evidence/stitch-visual/latest");
const manifest = JSON.parse(await readFile(join(runDir, "capture-manifest.json"), "utf8"));

async function raw(path) {
  const { data, info } = await sharp(path)
    .ensureAlpha()
    .raw()
    .toBuffer({ resolveWithObject: true });
  return { data, width: info.width, height: info.height };
}

/** Resize the application capture to the reference frame so both cover the same area. */
async function normalise(appPath, width, height) {
  const out = await sharp(appPath)
    .resize(width, height, { fit: "fill", kernel: "lanczos3" })
    .png()
    .toBuffer();
  return out;
}

function metrics(left, right, width, height) {
  let sum = 0;
  let over8 = 0;
  let max = 0;
  let minX = width;
  let minY = height;
  let maxX = -1;
  let maxY = -1;
  const pixels = width * height;
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) {
      const index = (y * width + x) * 4;
      const dr = Math.abs(left[index] - right[index]);
      const dg = Math.abs(left[index + 1] - right[index + 1]);
      const db = Math.abs(left[index + 2] - right[index + 2]);
      const delta = Math.max(dr, dg, db);
      sum += dr + dg + db;
      if (delta > 8) {
        over8 += 1;
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
      }
      if (delta > max) max = delta;
    }
  }
  return {
    meanAbsoluteChannelDelta: Number((sum / (pixels * 3)).toFixed(3)),
    differingPixelRatio: Number((over8 / pixels).toFixed(5)),
    maxChannelDelta: max,
    differenceBox:
      maxX < 0
        ? null
        : { x: minX, y: minY, width: maxX - minX + 1, height: maxY - minY + 1 },
  };
}

const results = [];

for (const artifact of manifest.artifacts) {
  const referencePath = join(repoRoot, artifact.referencePng);
  const appPath = join(runDir, artifact.appPng);
  if (!artifact.captured || !existsSync(referencePath) || !existsSync(appPath)) {
    results.push({
      id: artifact.id,
      compared: false,
      reason: !artifact.captured
        ? `capture failed: ${artifact.failure ?? "unknown"}`
        : "missing reference or capture file",
    });
    continue;
  }

  const referenceMeta = await sharp(referencePath).metadata();
  const width = referenceMeta.width;
  const height = referenceMeta.height;
  const normalised = await normalise(appPath, width, height);
  const ref = await raw(referencePath);
  const app = await raw(normalised);

  const diff = Buffer.alloc(width * height * 4);
  for (let index = 0; index < width * height; index += 1) {
    const offset = index * 4;
    diff[offset] = Math.min(255, Math.abs(ref.data[offset] - app.data[offset]) * 3);
    diff[offset + 1] = Math.min(255, Math.abs(ref.data[offset + 1] - app.data[offset + 1]) * 3);
    diff[offset + 2] = Math.min(255, Math.abs(ref.data[offset + 2] - app.data[offset + 2]) * 3);
    diff[offset + 3] = 255;
  }

  await sharp(normalised).toFile(join(runDir, "app", `${artifact.id}.normalised.png`));
  await sharp(diff, { raw: { width, height, channels: 4 } })
    .png()
    .toFile(join(runDir, "app", `${artifact.id}.diff.png`));
  await sharp({
    create: { width: width * 2 + 16, height, channels: 4, background: "#101010" },
  })
    .composite([
      { input: referencePath, left: 0, top: 0 },
      { input: normalised, left: width + 16, top: 0 },
    ])
    .png()
    .toFile(join(runDir, "app", `${artifact.id}.side-by-side.png`));
  await sharp(referencePath)
    .composite([{ input: normalised, blend: "overlay" }])
    .png()
    .toFile(join(runDir, "app", `${artifact.id}.overlay.png`));

  const measured = metrics(ref.data, app.data, width, height);
  results.push({
    id: artifact.id,
    compared: true,
    route: artifact.route,
    state: artifact.state,
    viewport: artifact.viewport,
    reference: { path: artifact.referencePng, width, height },
    application: { path: artifact.appPng },
    evidence: {
      sideBySide: `app/${artifact.id}.side-by-side.png`,
      overlay: `app/${artifact.id}.overlay.png`,
      difference: `app/${artifact.id}.diff.png`,
    },
    ...measured,
    blocked: artifact.blocked,
    consoleErrors: artifact.errors,
  });
  process.stdout.write(
    `${artifact.id}: mean d=${measured.meanAbsoluteChannelDelta} ratio=${measured.differingPixelRatio}\n`,
  );
}

const summaryPath = join(runDir, "comparison.json");
await writeFile(
  summaryPath,
  `${JSON.stringify(
    {
      kind: "vividgen-stitch-visual-comparison",
      capturedAt: manifest.capturedAt,
      sourceSha: manifest.sourceSha,
      workingTreeDirty: manifest.workingTreeDirty,
      method:
        "Application screenshot resized to the reference frame, per-channel absolute difference measured at deviceScaleFactor 1. Measurements are evidence, not an acceptance verdict.",
      compared: results.filter((item) => item.compared).length,
      notCompared: results.filter((item) => !item.compared).length,
      artifacts: results,
    },
    null,
    2,
  )}\n`,
);
process.stdout.write(`\ncomparison: ${summaryPath}\n`);
