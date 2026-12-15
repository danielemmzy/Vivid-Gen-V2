import assert from "node:assert/strict";
import test from "node:test";
import {
  cancelGenerationTitleEdit,
  confirmGenerationTitleEdit,
  beginGenerationTitleEdit,
  isGenerationPollCurrent,
  normalizeGenerationTitle,
  canDownloadGeneration,
} from "./generation-detail-model.ts";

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

test("opening rename starts from the latest committed server title", () => {
  assert.deepEqual(beginGenerationTitleEdit("Server title"), {
    draft: "Server title",
    editing: true,
  });
});

test("cancelling rename discards the draft and restores the committed title", () => {
  assert.deepEqual(cancelGenerationTitleEdit("Server title"), {
    draft: "Server title",
    editing: false,
  });
});

test("successful rename commits the title returned by the server", () => {
  assert.deepEqual(confirmGenerationTitleEdit("Canonical server title"), {
    draft: "Canonical server title",
    editing: false,
  });
});

test("a poll started before a saved mutation cannot replace the newer result", () => {
  assert.equal(isGenerationPollCurrent(4, 5), false);
  assert.equal(isGenerationPollCurrent(5, 5), true);
});

test("generation download is available only for a completed saved result", () => {
  assert.equal(
    canDownloadGeneration("completed", "https://preview.example/video"),
    true,
  );
  assert.equal(canDownloadGeneration("completed", null), false);
  assert.equal(
    canDownloadGeneration("processing", "https://preview.example/video"),
    false,
  );
});
