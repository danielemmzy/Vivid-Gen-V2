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
