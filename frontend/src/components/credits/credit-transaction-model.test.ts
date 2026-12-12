import assert from "node:assert/strict";
import test from "node:test";
import {
  filterCreditTransactions,
  serializeCreditTransactionsCsv,
  type CreditTransactionRow,
} from "./credit-transaction-model.ts";

const rows: CreditTransactionRow[] = [
  {
    id: "reservation-1",
    type: "GENERATION_RESERVATION",
    amount: -120,
    balance_before: 500,
    balance_after: 380,
    description: "Text-to-video studio",
    created_at: "2026-12-01T12:00:00Z",
  },
  {
    id: "purchase-1",
    type: "PURCHASE",
    amount: 1000,
    balance_before: 380,
    balance_after: 1380,
    description: 'Creator pack, "December"',
    created_at: "2026-12-02T12:00:00Z",
  },
  {
    id: "refund-1",
    type: "GENERATION_REFUND",
    amount: 120,
    balance_before: 260,
    balance_after: 380,
    description: "Refund: provider error",
    created_at: "2026-12-03T12:00:00Z",
  },
];

test("credit activity filters map ledger entries to generation, top-up, and refund groups", () => {
  assert.deepEqual(
    filterCreditTransactions(rows, { category: "generation" }).map(
      (row) => row.id,
    ),
    ["reservation-1"],
  );
  assert.deepEqual(
    filterCreditTransactions(rows, { category: "topups" }).map((row) => row.id),
    ["purchase-1"],
  );
  assert.deepEqual(
    filterCreditTransactions(rows, { category: "refunds" }).map(
      (row) => row.id,
    ),
    ["refund-1"],
  );
});

test("credit activity search matches descriptions without changing ledger rows", () => {
  assert.deepEqual(
    filterCreditTransactions(rows, { category: "all", query: "DECEMBER" }).map(
      (row) => row.id,
    ),
    ["purchase-1"],
  );
  assert.equal(rows.length, 3);
});

test("CSV export quotes ledger descriptions and neutralizes spreadsheet formulas", () => {
  const csv = serializeCreditTransactionsCsv([
    {
      id: "purchase-1",
      type: "PURCHASE",
      amount: 1000,
      balance_before: 380,
      balance_after: 1380,
      description: '=HYPERLINK("https://bad.example")',
      created_at: "2026-12-02T12:00:00Z",
    },
  ]);

  assert.equal(
    csv,
    '"id","type","description","amount","balance_before","balance_after","created_at"\r\n"purchase-1","PURCHASE","\'=HYPERLINK(""https://bad.example"")","1000","380","1380","2026-12-02T12:00:00Z"',
  );
});
