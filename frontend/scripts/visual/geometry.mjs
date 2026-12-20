#!/usr/bin/env node
/**
 * Structural design-fidelity comparison: approved Stitch frame vs live app.
 *
 * Loads each approved reference `code.html` and the matching application route
 * in the same headless Chromium at the same viewport, then extracts a
 * comparable *design fingerprint* from both documents:
 *
 *   - surface palette (background colours, weighted by painted area)
 *   - typography palette (family / size / weight, weighted by text length)
 *   - corner-radius palette, border colours
 *   - shell geometry (sidebar width, header height, content offset)
 *
 * The output is a numeric delta per artifact. It is measurement, not an
 * acceptance verdict, and it makes no claim about visual judgement: a reviewer
 * decides whether the remaining delta is acceptable.
 *
 * Usage:
 *   node scripts/visual/geometry.mjs \
 *     --base-url http://127.0.0.1:3001 \
 *     --session-state /tmp/vgv/storage-state.json \
 *     --fixtures /tmp/vgv/fixtures.json \
 *     --out docs/audits/evidence/stitch-visual/<run-id> \
 *     [--only studio_dashboard]
 */

import { chromium } from "playwright";
import { execFileSync } from "node:child_process";
import { readFile, mkdir, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { LAUNCH_ARTIFACTS, REFERENCE_ROOT } from "./stitch-inventory.mjs";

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
const fixtures = args.fixtures
  ? JSON.parse(await readFile(resolve(args.fixtures), "utf8"))
  : {};
const only = args.only ? new Set(String(args.only).split(",")) : null;
const storageState = args["session-state"]
  ? JSON.parse(await readFile(resolve(args["session-state"]), "utf8"))
  : undefined;

const FREEZE = `
  *, *::before, *::after {
    animation-duration: 0s !important; animation-delay: 0s !important;
    transition-duration: 0s !important; transition-delay: 0s !important;
  }
`;

/** Runs inside the page: returns a comparable design fingerprint. */
const FINGERPRINT = () => {
  const painted = (element) => {
    const rect = element.getBoundingClientRect();
    if (rect.width < 4 || rect.height < 4) return 0;
    const style = getComputedStyle(element);
    if (style.visibility === "hidden" || style.display === "none") return 0;
    if (Number(style.opacity) === 0) return 0;
    return rect.width * rect.height;
  };
  const push = (map, key, weight) => {
    if (weight <= 0) return;
    map[key] = (map[key] ?? 0) + weight;
  };

  const surfaces = {};
  const fonts = {};
  const radii = {};
  const borders = {};
  let totalArea = 0;

  for (const element of Array.from(document.querySelectorAll("body, body *"))) {
    const area = painted(element);
    if (!area) continue;
    totalArea += area;
    const style = getComputedStyle(element);
    const bg = style.backgroundColor;
    if (bg && bg !== "rgba(0, 0, 0, 0)" && bg !== "transparent") {
      push(surfaces, bg, area);
    }
    const radius = parseFloat(style.borderTopLeftRadius) || 0;
    if (radius > 0 && bg !== "rgba(0, 0, 0, 0)") push(radii, `${Math.round(radius)}px`, area);
    const bw = parseFloat(style.borderTopWidth) || 0;
    if (bw > 0 && style.borderTopStyle !== "none") {
      push(borders, style.borderTopColor, area);
    }
    const direct = Array.from(element.childNodes)
      .filter((node) => node.nodeType === Node.TEXT_NODE)
      .map((node) => node.textContent.trim())
      .join(" ")
      .trim();
    if (direct.length > 0) {
      push(
        fonts,
        `${style.fontFamily.split(",")[0].replace(/["']/g, "").trim()}|${style.fontSize}|${style.fontWeight}`,
        direct.length,
      );
    }
  }

  const share = (map, total) =>
    Object.entries(map)
      .map(([key, weight]) => ({ key, share: Number((weight / total).toFixed(4)) }))
      .sort((left, right) => right.share - left.share)
      .slice(0, 8);

  const aside = document.querySelector("aside, [data-sidebar]");
  const header = document.querySelector("header");
  const main = document.querySelector("main");
  const h1 = document.querySelector("h1");

  const box = (element) => {
    if (!element) return null;
    const rect = element.getBoundingClientRect();
    return {
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      x: Math.round(rect.x),
      y: Math.round(rect.y),
    };
  };
  const type = (element) => {
    if (!element) return null;
    const style = getComputedStyle(element);
    return {
      fontFamily: style.fontFamily.split(",")[0].replace(/["']/g, "").trim(),
      fontSize: style.fontSize,
      fontWeight: style.fontWeight,
      lineHeight: style.lineHeight,
      letterSpacing: style.letterSpacing,
    };
  };

  return {
    title: document.title,
    surfacePalette: share(surfaces, totalArea || 1),
    typographyPalette: share(fonts, Object.values(fonts).reduce((sum, v) => sum + v, 0) || 1),
    radiusPalette: share(radii, Object.values(radii).reduce((sum, v) => sum + v, 0) || 1),
    borderPalette: share(borders, Object.values(borders).reduce((sum, v) => sum + v, 0) || 1),
    geometry: {
      sidebar: box(aside),
      header: box(header),
      main: box(main),
      heading: box(h1),
    },
    headingType: type(h1),
  };
};

function fillTemplate(text) {
  return text.replace(/\{(\w+)\}/g, (match, key) => {
    if (fixtures[key] === undefined) throw new Error(`missing fixture ${key}`);
    return String(fixtures[key]);
  });
}

function delta(reference, application) {
  const setOf = (palette) => new Set((palette ?? []).map((entry) => entry.key));
  const paletteDelta = (label, refPalette, appPalette) => {
    const refSet = setOf(refPalette);
    const appSet = setOf(appPalette);
    return {
      kind: label,
      missingFromApplication: [...refSet].filter((key) => !appSet.has(key)),
      extraInApplication: [...appSet].filter((key) => !refSet.has(key)),
      shared: [...refSet].filter((key) => appSet.has(key)),
    };
  };
  const geometryDelta = (label, refBox, appBox) => {
    if (!refBox || !appBox) return { kind: label, comparable: false };
    return {
      kind: label,
      comparable: true,
      widthDelta: appBox.width - refBox.width,
      heightDelta: appBox.height - refBox.height,
      xDelta: appBox.x - refBox.x,
    };
  };
  return [
    paletteDelta("surfaces", reference.surfacePalette, application.surfacePalette),
    paletteDelta("typography", reference.typographyPalette, application.typographyPalette),
    paletteDelta("radius", reference.radiusPalette, application.radiusPalette),
    geometryDelta("sidebar", reference.geometry.sidebar, application.geometry.sidebar),
    geometryDelta("header", reference.geometry.header, application.geometry.header),
    geometryDelta("heading", reference.geometry.heading, application.geometry.heading),
  ];
}

const browser = await chromium.launch();
const results = [];

for (const artifact of LAUNCH_ARTIFACTS) {
  if (only && !only.has(artifact.id)) continue;
  const referenceFile = join(repoRoot, REFERENCE_ROOT, artifact.id, "code.html");
  let referenceFingerprint = null;
  let applicationFingerprint = null;
  const notes = [];

  try {
    const context = await browser.newContext({
      viewport: artifact.viewport,
      deviceScaleFactor: 1,
      colorScheme: "dark",
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    await page.goto(pathToFileURL(referenceFile).href, {
      waitUntil: "networkidle",
      timeout: 60_000,
    });
    await page.addStyleTag({ content: FREEZE });
    await page.waitForTimeout(800);
    referenceFingerprint = await page.evaluate(FINGERPRINT);
    await context.close();
  } catch (error) {
    notes.push(`reference load failed: ${String(error?.message ?? error).slice(0, 200)}`);
  }

  try {
    const context = await browser.newContext({
      viewport: artifact.viewport,
      deviceScaleFactor: 1,
      colorScheme: "dark",
      reducedMotion: "reduce",
      ...(storageState ? { storageState } : {}),
    });
    const page = await context.newPage();
    await page.goto(`${baseUrl}${fillTemplate(artifact.route)}`, {
      waitUntil: "networkidle",
      timeout: 90_000,
    });
    await page.addStyleTag({ content: FREEZE });
    await page.waitForTimeout(800);
    applicationFingerprint = await page.evaluate(FINGERPRINT);
    await context.close();
  } catch (error) {
    notes.push(`application load failed: ${String(error?.message ?? error).slice(0, 200)}`);
  }

  // An empty surface palette means the page had not painted (a recompiling
  // dev server, for example). Never record that as a comparable measurement.
  const referenceUsable = Boolean(referenceFingerprint?.surfacePalette?.length);
  const applicationUsable = Boolean(applicationFingerprint?.surfacePalette?.length);
  if (!referenceUsable && referenceFingerprint) notes.push("reference produced no painted surfaces");
  if (!applicationUsable && applicationFingerprint) notes.push("application produced no painted surfaces");

  results.push({
    id: artifact.id,
    route: artifact.route,
    state: artifact.state,
    viewport: artifact.viewport,
    compared: referenceUsable && applicationUsable,
    reference: referenceFingerprint,
    application: applicationFingerprint,
    deltas:
      referenceUsable && applicationUsable
        ? delta(referenceFingerprint, applicationFingerprint)
        : null,
    notes,
  });
  process.stdout.write(
    `${artifact.id}: ${referenceUsable && applicationUsable ? "measured" : "incomplete"} ${notes.join("; ")}\n`,
  );
}

await browser.close();
await mkdir(join(outDir), { recursive: true });
const sha = (() => {
  try {
    return execFileSync("git", ["rev-parse", "HEAD"], { cwd: repoRoot, encoding: "utf8" }).trim();
  } catch {
    return "unknown";
  }
})();
await writeFile(
  join(outDir, "geometry.json"),
  `${JSON.stringify(
    {
      kind: "vividgen-stitch-geometry-comparison",
      measuredAt: new Date().toISOString(),
      sourceSha: sha,
      method:
        "Reference code.html and the live application are rendered in the same headless Chromium at the reference viewport. Surface/typography/radius/border palettes are area- or text-weighted; shell geometry is measured in CSS pixels. Deltas are measurements, not an acceptance verdict.",
      artifacts: results,
    },
    null,
    2,
  )}\n`,
);
process.stdout.write(`\ngeometry: ${join(outDir, "geometry.json")}\n`);
