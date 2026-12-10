import type { ReviewDecision } from "~/lib/admin-review-forms";

const MAX_EVIDENCE_CHARS = 4000;

export function formatReviewEvidence(evidence: unknown): string {
  if (evidence === null || evidence === undefined)
    return "No evidence recorded.";

  let serialized: string;
  try {
    serialized = JSON.stringify(evidence, null, 2);
  } catch {
    return "Evidence could not be displayed.";
  }

  if (!serialized) return "No evidence recorded.";
  if (serialized.length <= MAX_EVIDENCE_CHARS) return serialized;
  return `${serialized.slice(0, MAX_EVIDENCE_CHARS)}\n… evidence shortened`;
}

export function hasVerifiedProviderObservation(
  evidence: Record<string, unknown>,
): boolean {
  const observation = evidence.verified_provider_observation;
  if (!observation || typeof observation !== "object") return false;
  const value = observation as Record<string, unknown>;
  return (
    value.verification === "provider_adapter_authenticated" &&
    value.provider === "fal" &&
    value.provider_request_id === evidence.provider_request_id &&
    typeof value.model_id === "string" &&
    typeof value.provider_model_id === "string" &&
    [
      "accepted",
      "processing",
      "completed",
      "provider_terminal_failure",
      "definitively_not_accepted",
    ].includes(String(value.outcome))
  );
}

export function providerReviewDecisions(
  evidence: Record<string, unknown>,
): ReviewDecision[] {
  const observation = evidence.verified_provider_observation;
  if (!observation || typeof observation !== "object") return [];
  const value = observation as Record<string, unknown>;
  if (!hasVerifiedProviderObservation(evidence)) return [];
  if (value.outcome === "provider_terminal_failure") return ["provider_failed"];
  if (value.outcome === "definitively_not_accepted")
    return ["provider_not_accepted"];
  if (value.outcome === "completed") return [];
  return ["provider_accepted"];
}
