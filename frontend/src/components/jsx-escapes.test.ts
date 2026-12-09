import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import test from "node:test";

/**
 * Guard against a real, user-visible defect class.
 *
 * `\u2014` inside a JS string becomes an em dash, but the same text written
 * directly between JSX tags is rendered literally, so a page shows
 * "Podcast \u2192 Video" instead of "Podcast → Video". TypeScript, ESLint and
 * `next build` all accept it, so only a content check catches it.
 *
 * The heuristic looks at every `\uXXXX` on a line and skips the ones that sit
 * inside single, double, or backtick quotes, where the escape is valid and
 * intended. Comment-only lines are skipped. That covers entity-free text such
 * as `{a} \u00b7 {b}` (flagged) while leaving `?? "\u2014"` alone.
 */

const SRC = join(process.cwd(), "src");

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) return walk(full);
    return full;
  });
}

/** Count unescaped occurrences of `quote` before `end` on one line. */
function countQuotes(line: string, quote: string, end: number): number {
  let count = 0;
  for (let index = 0; index < end; index += 1) {
    if (line[index] === "\\") {
      index += 1;
      continue;
    }
    if (line[index] === quote) count += 1;
  }
  return count;
}

void test("JSX text uses real characters instead of \\uXXXX escapes", () => {
  const problems: string[] = [];

  for (const file of walk(SRC).filter((path) => path.endsWith(".tsx"))) {
    const lines = readFileSync(file, "utf8").split(/\r?\n/);
    let inBlockComment = false;

    lines.forEach((line, index) => {
      const trimmed = line.trim();
      if (inBlockComment) {
        if (trimmed.includes("*/")) inBlockComment = false;
        return;
      }
      if (trimmed.startsWith("/*") || trimmed.startsWith("{/*")) {
        if (!trimmed.includes("*/")) inBlockComment = true;
        return;
      }
      if (trimmed.startsWith("//") || trimmed.startsWith("*")) return;

      const escape = /\\u[0-9a-fA-F]{4}/g;
      for (let match = escape.exec(line); match; match = escape.exec(line)) {
        const at = match.index;
        const inString =
          countQuotes(line, '"', at) % 2 === 1 ||
          countQuotes(line, "'", at) % 2 === 1 ||
          countQuotes(line, "`", at) % 2 === 1;
        if (inString) continue;
        problems.push(
          `${relative(SRC, file)}:${index + 1}: ${match[0]} — ${trimmed}`,
        );
      }
    });
  }

  assert.deepEqual(
    problems,
    [],
    `Write the literal character in JSX text; a \\uXXXX escape is shown verbatim:\n${problems.join("\n")}`,
  );
});
