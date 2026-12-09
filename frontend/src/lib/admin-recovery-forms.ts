export function validateAdminAction(action: string): string | null {
  const value = action.trim();
  if (value.length < 8) return "Record a next step of at least 8 characters.";
  if (value.length > 1000) return "The next step is too long.";
  return null;
}

export function validateEvidenceForm(
  evidenceType: string,
  note: string,
): string | null {
  const type = evidenceType.trim();
  const value = note.trim();
  if (!type || type.length > 64)
    return "Enter an evidence type (up to 64 characters).";
  if (!value || value.length > 2000)
    return "Enter an evidence note (up to 2,000 characters).";
  return null;
}

export function validateCreditCorrectionForm(
  sourceTransactionId: string,
  amount: string,
  reason: string,
): string | null {
  const source = sourceTransactionId.trim();
  const value = Number(amount);
  const normalizedReason = reason.trim();
  if (!source || source.length > 128)
    return "Enter a settled transaction ID (up to 128 characters).";
  if (!Number.isSafeInteger(value) || value === 0)
    return "Enter a non-zero whole-credit amount.";
  if (normalizedReason.length < 12)
    return "Explain the correction in at least 12 characters.";
  if (normalizedReason.length > 2000)
    return "The correction reason is too long.";
  return null;
}
