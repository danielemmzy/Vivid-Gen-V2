import test from "node:test";
import assert from "node:assert/strict";
import { isProjectInFlight, isShotInFlight, shouldPollProject } from "./project-poll-status.ts";

void test("polls while a project or shot is in flight", () => {
  assert.equal(isProjectInFlight("processing"), true);
  assert.equal(isProjectInFlight("completed"), false);
  assert.equal(isShotInFlight("queued"), true);
  assert.equal(isShotInFlight("failed"), false);
  assert.equal(shouldPollProject("awaiting_approval", []), false);
  assert.equal(shouldPollProject("completed", [{ status: "processing" }]), true);
});
