import assert from "node:assert/strict";
import test from "node:test";
import { fixtureQueryPlan } from "../../e2e/test-database.ts";

const env = {
  APP_ENV: "test", VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED: "true",
  VIVIDGEN_TEST_INSTANCE_ID: "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1",
  VIVIDGEN_EXPECTED_TEST_INSTANCE_ID: "9e2eaf0d-6226-4a91-bcd8-e5bd17c4d0f1",
};

void test("fixture values are psql variables, not interpolated SQL", () => {
  const value = "synthetic'; DELETE FROM core.project; --";
  const plan = fixtureQueryPlan("SELECT :'owner'", { owner: value }, env, "test-container");
  assert.equal(plan.input.includes(value), false);
  assert.ok(plan.input.includes("current_database()"));
  assert.ok(plan.input.includes("current_user"));
  assert.ok(plan.input.includes("cluster_name"));
  assert.ok(plan.input.includes("\\if :identity_verified"));
  assert.ok(plan.args.includes("vividgen_app"));
  assert.ok(plan.args.includes("vividgen_p0_test"));
  assert.ok(plan.args.includes(`owner=${value}`));
  assert.equal(plan.args.includes("postgres"), false);
});

void test("fixture query refuses missing or mismatched isolated identity", () => {
  assert.throws(() => fixtureQueryPlan("SELECT 1", {}, {}, "test-container"));
  assert.throws(() => fixtureQueryPlan("SELECT 1", {}, { ...env, APP_ENV: "production" }, "test-container"));
  assert.throws(() => fixtureQueryPlan("SELECT 1", {}, { ...env, VIVIDGEN_EXPECTED_TEST_INSTANCE_ID: "different" }, "test-container"));
});

void test("fixture query refuses unsafe variable names and psql meta commands", () => {
  assert.throws(() => fixtureQueryPlan("SELECT 1", { "x\\n\\! bad": "v" }, env, "test-container"));
  assert.throws(() => fixtureQueryPlan("\\! echo forbidden", {}, env, "test-container"));
});
