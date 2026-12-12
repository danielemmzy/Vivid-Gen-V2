import assert from "node:assert/strict";
import test from "node:test";
import {
  productionRefundStatusCopy,
  summarizeGenerationCredits,
} from "./generation-credit-summary-model.ts";

void test("an active generation keeps the uncharged reservation visibly held", () => {
  assert.deepEqual(
    summarizeGenerationCredits({
      status: "processing",
      credits_reserved: 120,
      credits_charged: 30,
    }),
    { reserved: 120, charged: 30, held: 90, settled: false },
  );
});

void test("unknown and cancellation-requested states remain held until confirmed", () => {
  assert.equal(
    summarizeGenerationCredits({
      status: "cancellation_requested",
      credits_reserved: 120,
      credits_charged: 30,
    }).held,
    90,
  );
  assert.equal(
    summarizeGenerationCredits({
      status: "unrecognized_future_status",
      credits_reserved: 80,
      credits_charged: 0,
    }).held,
    80,
  );
});

void test("a terminal generation has no hold and retains its final charge", () => {
  assert.deepEqual(
    summarizeGenerationCredits({
      status: "completed",
      credits_reserved: 120,
      credits_charged: 74,
    }),
    { reserved: 120, charged: 74, held: 0, settled: true },
  );
});

void test("refund and cancellation terminal states show no held credits", () => {
  for (const status of ["refunded", "cancelled", "failed"]) {
    assert.equal(
      summarizeGenerationCredits({
        status,
        credits_reserved: 50,
        credits_charged: 0,
      }).held,
      0,
    );
  }
});

void test("refund processing and escalated review have distinct customer statuses", () => {
  assert.match(
    productionRefundStatusCopy("refund_processing")?.message ?? "",
    /processing/,
  );
  assert.match(
    productionRefundStatusCopy("escalated")?.message ?? "",
    /needs review/,
  );
  assert.equal(productionRefundStatusCopy("settled"), null);
});
