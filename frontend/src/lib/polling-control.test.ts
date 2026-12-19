import assert from "node:assert/strict";
import test from "node:test";
import { getPollingDelay, shouldSchedulePoll } from "./polling-control.ts";

test("does not schedule polling while hidden, terminal, or already in flight", () => {
  assert.equal(shouldSchedulePoll({ visible: false, terminal: false, inFlight: false }), false);
  assert.equal(shouldSchedulePoll({ visible: true, terminal: true, inFlight: false }), false);
  assert.equal(shouldSchedulePoll({ visible: true, terminal: false, inFlight: true }), false);
  assert.equal(shouldSchedulePoll({ visible: true, terminal: false, inFlight: false }), true);
});

test("backs off transient failures without changing the normal polling cadence", () => {
  assert.equal(getPollingDelay(0), 4000);
  assert.equal(getPollingDelay(1), 8000);
  assert.equal(getPollingDelay(10), 30000);
});
