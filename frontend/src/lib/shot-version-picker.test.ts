import assert from "node:assert/strict";
import test from "node:test";
import { canSelectShotVersion } from "./shot-version-picker.ts";

void test("only completed, unselected versions can be activated", () => {
  assert.equal(
    canSelectShotVersion({ status: "completed", selected: false }, false),
    true,
  );
  assert.equal(
    canSelectShotVersion({ status: "failed", selected: false }, false),
    false,
  );
  assert.equal(
    canSelectShotVersion({ status: "processing", selected: false }, false),
    false,
  );
  assert.equal(
    canSelectShotVersion({ status: "completed", selected: true }, false),
    false,
  );
  assert.equal(
    canSelectShotVersion({ status: "completed", selected: false }, true),
    false,
  );
});
