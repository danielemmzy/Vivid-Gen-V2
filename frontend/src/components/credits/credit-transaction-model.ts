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
