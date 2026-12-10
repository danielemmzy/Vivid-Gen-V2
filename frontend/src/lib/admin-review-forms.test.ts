import assert from "node:assert/strict";
import test from "node:test";
import { validateResolutionInput } from "./admin-review-forms.ts";

void test("provider acceptance requires a request id and a decision reason", () => {
  assert.equal(
    validateResolutionInput({
      decision: "provider_accepted",
      reason: "Provider request was found.",
      provider_request_id: "",
    }),
    "Enter the provider request ID before continuing.",
  );
});

void test("provider failure refunds also require a confirmed request id", () => {
  assert.equal(
    validateResolutionInput({
      decision: "provider_failed",
      reason: "Provider confirms this generation failed.",
      provider_request_id: "",
    }),
    "Enter the provider request ID before continuing.",
  );
});

void test("a not-accepted decision rejects a conflicting provider request ID", () => {
  assert.equal(
    validateResolutionInput({
      decision: "provider_not_accepted",
      reason: "Provider confirmed no request was accepted.",
      provider_request_id: "req-123",
    }),
    "Remove the provider request ID for this decision.",
  );
});
