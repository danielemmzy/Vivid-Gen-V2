import assert from "node:assert/strict";
import test from "node:test";
import { formatBytes } from "./storage-display.ts";

void test("storage sizes are formatted without implying unknown bytes are zero", () => {
  assert.equal(formatBytes(0), "0 B");
  assert.equal(formatBytes(1), "1 B");
  assert.equal(formatBytes(1536), "1.5 KB");
  assert.equal(formatBytes(1048576), "1 MB");
});
