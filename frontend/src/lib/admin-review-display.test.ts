import assert from "node:assert/strict";
import test from "node:test";
import {
  formatReviewEvidence,
  hasVerifiedProviderObservation,
  providerReviewDecisions,
} from "./admin-review-display.ts";

void test("review evidence is rendered as readable, bounded JSON", () => {
  assert.equal(formatReviewEvidence({ attempt: 2 }), '{\n  "attempt": 2\n}');
  assert.equal(formatReviewEvidence(null), "No evidence recorded.");
});

void test("matching authenticated Fal evidence offers only its safe resolution", () => {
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
  assert.equal(hasVerifiedProviderObservation(evidence), true);
  assert.deepEqual(providerReviewDecisions(evidence), ["provider_accepted"]);
  assert.deepEqual(
    providerReviewDecisions({
      ...evidence,
      verified_provider_observation: {
        ...evidence.verified_provider_observation,
        outcome: "provider_terminal_failure",
      },
    }),
    ["provider_failed"],
  );
  assert.deepEqual(
    providerReviewDecisions({
      ...evidence,
      verified_provider_observation: {
        ...evidence.verified_provider_observation,
        outcome: "completed",
      },
    }),
    [],
  );
  assert.equal(
    hasVerifiedProviderObservation({
      ...evidence,
      verified_provider_observation: {
        ...evidence.verified_provider_observation,
        provider_request_id: "another-request",
      },
    }),
    false,
  );
});
