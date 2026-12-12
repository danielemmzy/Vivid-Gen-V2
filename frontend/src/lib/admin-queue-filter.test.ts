import assert from "node:assert/strict";
import test from "node:test";
import { matchesAdminQueueSearch } from "./admin-queue-filter.ts";

void test("admin queue search matches any supplied identifier or detail", () => {
  assert.equal(
    matchesAdminQueueSearch("gen-42", "case-1", "gen-42", "Fal"),
    true,
  );
  assert.equal(
    matchesAdminQueueSearch("payment", "case-1", "user-2", "Payment review"),
    true,
  );
  assert.equal(matchesAdminQueueSearch("missing", "case-1", "user-2"), false);
});

void test("admin queue search trims whitespace and ignores case", () => {
  assert.equal(matchesAdminQueueSearch("  FAL ", "Provider: fal"), true);
  assert.equal(matchesAdminQueueSearch("  ", "anything"), true);
});
