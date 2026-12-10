export type ReviewDecision =
  | "provider_not_accepted"
  | "provider_accepted"
  | "provider_failed";

export interface ReviewResolutionInput {
  decision: ReviewDecision;
  reason: string;
  provider_request_id: string;
}

export function validateResolutionInput(
  input: ReviewResolutionInput,
): string | null {
  const reason = input.reason.trim();
  const requestId = input.provider_request_id.trim();
  if (reason.length < 12)
    return "Add a decision reason of at least 12 characters.";
  if (reason.length > 2000) return "The decision reason is too long.";

  if (
    input.decision === "provider_accepted" ||
    input.decision === "provider_failed"
  ) {
    if (!requestId) return "Enter the provider request ID before continuing.";
    if (requestId.length > 255) return "The provider request ID is too long.";
  } else if (requestId) {
    return "Remove the provider request ID for this decision.";
  }

  return null;
}
