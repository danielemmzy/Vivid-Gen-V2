export type CreditTransactionRow = {
  id: string;
  type: string;
  amount: number;
  balance_before: number;
  balance_after: number;
  description: string | null;
  created_at: string;
};

export type CreditActivityCategory =
  | "all"
  | "generation"
  | "topups"
  | "refunds";

const CATEGORY_TYPES: Record<
  Exclude<CreditActivityCategory, "all">,
  string[]
> = {
  generation: ["GENERATION_RESERVATION", "GENERATION_CHARGE"],
  topups: ["PURCHASE", "SUBSCRIPTION_RENEWAL", "GRANT"],
  refunds: ["GENERATION_REFUND"],
};

export function filterCreditTransactions<T extends CreditTransactionRow>(
  transactions: T[],
  filters: { category: CreditActivityCategory; query?: string },
): T[] {
  const query = filters.query?.trim().toLocaleLowerCase();
  return transactions.filter((transaction) => {
    const matchesCategory =
      filters.category === "all" ||
      CATEGORY_TYPES[filters.category].includes(transaction.type);
    const searchable = `${transaction.description ?? ""} ${transaction.type} ${transaction.amount} ${transaction.created_at}`;
    return (
      matchesCategory &&
      (!query || searchable.toLocaleLowerCase().includes(query))
    );
  });
}

function csvCell(value: string | number): string {
  const text = String(value);
  const safeText = /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
  return `"${safeText.replaceAll('"', '""')}"`;
}

export function serializeCreditTransactionsCsv(
  transactions: CreditTransactionRow[],
): string {
  const header = [
    "id",
    "type",
    "description",
    "amount",
    "balance_before",
    "balance_after",
    "created_at",
  ];
  const rows = transactions.map((transaction) => [
    transaction.id,
    transaction.type,
    transaction.description ?? "",
    transaction.amount,
    transaction.balance_before,
    transaction.balance_after,
    transaction.created_at,
  ]);
  return [header, ...rows]
    .map((row) => row.map(csvCell).join(","))
    .join("\r\n");
}

/**
 * Plain-language meaning of one ledger entry.
 *
 * A reservation is *held*, not spent: those credits leave the spendable balance
 * until the job settles. A charge is the settled spend on a delivered result; a
 * refund returns held or charged credits after a failure or cancellation. The
 * wording follows the ledger semantics the backend actually writes.
 */
const CREDIT_TYPE_EXPLANATION: Record<string, string> = {
  GRANT: "Added by Vivid without a purchase.",
  PURCHASE: "Credits added by a completed purchase.",
  SUBSCRIPTION_RENEWAL: "Credits added by a subscription renewal.",
  GENERATION_RESERVATION:
    "Held while the generation runs. Not spent yet \u2014 it becomes a charge or a refund when the job settles.",
  GENERATION_CHARGE: "Spent on a generation that was delivered.",
  GENERATION_REFUND:
    "Returned because the generation failed, was rejected, or was cancelled.",
  ADMIN_ADJUSTMENT: "Corrected by support with a recorded reason.",
};

export function creditTypeExplanation(type: string): string | null {
  return CREDIT_TYPE_EXPLANATION[type] ?? null;
}
