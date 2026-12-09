import assert from "node:assert/strict";
import test from "node:test";
import { formatReviewEvidence } from "./admin-review-display.ts";

void test("review evidence is rendered as readable, bounded JSON", () => {
  assert.equal(formatReviewEvidence({ attempt: 2 }), '{\n  "attempt": 2\n}');
  assert.equal(formatReviewEvidence(null), "No evidence recorded.");
});
