const TERMINAL_STATUSES = new Set([
  "completed",
  "failed",
  "refunded",
  "cancelled",
]);

export function summarizeGenerationCredits(generation: {
  status: string;
  credits_reserved: number;
  credits_charged: number;
}) {
  const reserved = Math.max(0, Math.trunc(generation.credits_reserved));
  const charged = Math.max(0, Math.trunc(generation.credits_charged));
  const settled = TERMINAL_STATUSES.has(generation.status);

  return {
    reserved,
    charged,
    held: settled ? 0 : Math.max(0, reserved - charged),
    settled,
  };
}

export function productionRefundStatusCopy(status: string) {
  if (status === "refund_processing") {
    return {
      label: "Refund processing",
      message:
        "Your refund is processing. We’ll update this status after the credit ledger confirms settlement. Completed scenes remain available.",
    };
  }
  if (status === "escalated") {
    return {
      label: "Refund under review",
      message:
        "Your refund needs review before it can be confirmed. Credits remain pending while Vivid checks the case. Completed scenes remain available.",
    };
  }
  return null;
}
