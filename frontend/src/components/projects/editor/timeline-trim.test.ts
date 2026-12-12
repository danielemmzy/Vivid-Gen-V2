import assert from "node:assert/strict";
import test from "node:test";

import { keyboardTrimDelta, trimPatchForDelta } from "./timeline-trim.ts";

test("trim patch keeps a visible clip when moving its start edge", () => {
  assert.deepEqual(
    trimPatchForDelta({
      edge: "start",
      trimStart: 1,
      trimEnd: 1,
      sourceDuration: 10,
      deltaSeconds: 3,
    }),
    { trimStart: 4 },
  );
  assert.deepEqual(
    trimPatchForDelta({
      edge: "start",
      trimStart: 1,
      trimEnd: 1,
      sourceDuration: 10,
      deltaSeconds: -4,
    }),
    { trimStart: 0 },
  );
});

test("trim patch keeps a visible clip when moving its end edge", () => {
  assert.deepEqual(
    trimPatchForDelta({
      edge: "end",
      trimStart: 1,
      trimEnd: 1,
      sourceDuration: 10,
      deltaSeconds: 2,
    }),
    { trimEnd: 0 },
  );
  assert.deepEqual(
    trimPatchForDelta({
      edge: "end",
      trimStart: 1,
      trimEnd: 1,
      sourceDuration: 10,
      deltaSeconds: -20,
    }),
    { trimEnd: 8.8 },
  );
});

test("trim handles map left and right keys to bounded trim deltas", () => {
  assert.equal(keyboardTrimDelta("ArrowRight"), 0.1);
  assert.equal(keyboardTrimDelta("ArrowLeft"), -0.1);
  assert.equal(keyboardTrimDelta("ArrowRight", true), 1);
  assert.equal(keyboardTrimDelta("Enter"), null);
});
