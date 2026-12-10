import assert from "node:assert/strict";
import test from "node:test";
import { normalizeGenerationTitle } from "./generation-detail-model.ts";

test("generation rename trims whitespace before saving", () => {
  assert.equal(normalizeGenerationTitle("  A new title  "), "A new title");
});

test("generation rename rejects blank and over-limit titles", () => {
  assert.equal(normalizeGenerationTitle(" \t "), null);
  assert.equal(normalizeGenerationTitle("a".repeat(201)), null);
});

test("generation rename accepts the backend title limit", () => {
  assert.equal(normalizeGenerationTitle("a".repeat(200)), "a".repeat(200));
});
