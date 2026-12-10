import assert from "node:assert/strict";
import test from "node:test";
import {
  formatReviewEvidence,
  hasResolutionEligibleProviderEvidence,
} from "./admin-review-display.ts";

void test("review evidence is rendered as readable, bounded JSON", () => {
  assert.equal(formatReviewEvidence({ attempt: 2 }), '{\n  "attempt": 2\n}');
  assert.equal(formatReviewEvidence(null), "No evidence recorded.");
});

void test("only matching authenticated active Fal evidence enables resolution", () => {
  const evidence = {
    provider_request_id: "fal-request-1",
    verified_provider_observation: {
      verification: "provider_adapter_authenticated",
      provider: "fal",
      provider_request_id: "fal-request-1",
      model_id: "flux-2",
      provider_model_id: "fal-ai/flux-2",
      outcome: "processing",
    },
  };
  assert.equal(hasResolutionEligibleProviderEvidence(evidence), true);
  assert.equal(
    hasResolutionEligibleProviderEvidence({
      ...evidence,
      verified_provider_observation: {
        ...evidence.verified_provider_observation,
        outcome: "provider_terminal_failure",
      },
    }),
    false,
  );
  assert.equal(
    hasResolutionEligibleProviderEvidence({
      ...evidence,
      verified_provider_observation: {
        ...evidence.verified_provider_observation,
        provider_request_id: "another-request",
      },
    }),
    false,
  );
});
