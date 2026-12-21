"use client";

import { useMemo, useState } from "react";
import { Download, Search } from "lucide-react";
import { formatDistanceToNow } from "date-fns/formatDistanceToNow";
import type { CreditTransaction } from "~/actions/credits";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { cn } from "~/lib/utils";
import {
  creditTypeExplanation,
  filterCreditTransactions,
  serializeCreditTransactionsCsv,
  type CreditActivityCategory,
} from "./credit-transaction-model";

const TYPE_LABELS: Record<string, string> = {
  GRANT: "Free credits",
  PURCHASE: "Purchase",
  SUBSCRIPTION_RENEWAL: "Subscription renewal",
  GENERATION_RESERVATION: "Reserved for generation",
  GENERATION_CHARGE: "Generation charge",
  GENERATION_REFUND: "Refund",
  ADMIN_ADJUSTMENT: "Adjustment",
};

const CATEGORIES: { key: CreditActivityCategory; label: string }[] = [
  { key: "all", label: "All activity" },
  { key: "generation", label: "Generations" },
  { key: "topups", label: "Top-ups" },
  { key: "refunds", label: "Refunds" },
];

export function CreditTransactionHistory({
  transactions,
}: {
  transactions: CreditTransaction[];
}) {
  const [category, setCategory] = useState<CreditActivityCategory>("all");
  const [query, setQuery] = useState("");
  const filtered = useMemo(
    () => filterCreditTransactions(transactions, { category, query }),
    [transactions, category, query],
  );

  function exportCsv() {
    const blob = new Blob([serializeCreditTransactionsCsv(filtered)], {
      type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "vivid-credit-activity-latest-100.csv";
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="space-y-3" aria-labelledby="credit-history-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="credit-history-title" className="text-sm font-medium">
            Transaction history
          </h2>
          <p className="text-muted-foreground mt-1 text-xs">
            Latest {transactions.length} ledger entries
          </p>
        </div>
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={exportCsv}
          disabled={filtered.length === 0}
        >
          <Download aria-hidden="true" />
          Export visible activity
        </Button>
      </div>

      {transactions.length === 0 ? (
        <div className="text-muted-foreground rounded-xl border py-10 text-center text-sm">
          No transactions yet. Your first credit activity will appear here.
        </div>
      ) : (
        <>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div
              className="flex flex-wrap gap-1"
              aria-label="Filter credit activity"
            >
              {CATEGORIES.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  aria-pressed={category === item.key}
                  onClick={() => setCategory(item.key)}
                  className={cn(
                    "focus-visible:ring-ring rounded-md px-3 py-2 text-xs transition-colors focus-visible:ring-2 focus-visible:outline-none",
                    category === item.key
                      ? "bg-secondary text-secondary-foreground"
                      : "text-muted-foreground hover:bg-muted hover:text-foreground",
                  )}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <label className="relative block w-full sm:max-w-xs">
              <Search
                aria-hidden="true"
                className="text-muted-foreground absolute top-2.5 left-3 size-4"
              />
              <Input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search activity"
                className="pl-9"
                aria-label="Search credit activity"
              />
            </label>
          </div>

          {filtered.length === 0 ? (
            <div className="text-muted-foreground rounded-xl border border-dashed py-8 text-center text-sm">
              No credit activity matches these filters.
            </div>
          ) : (
            <div className="divide-border overflow-hidden rounded-xl border">
              {filtered.map((txn) => (
                <div
                  key={txn.id}
                  className="flex items-center justify-between gap-4 border-b px-4 py-3 last:border-b-0"
                >
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium">
                      {TYPE_LABELS[txn.type] ?? txn.type}
                    </p>
                    <p className="text-muted-foreground truncate text-xs">
                      {txn.description ?? "—"} ·{" "}
                      {formatDistanceToNow(new Date(txn.created_at), {
                        addSuffix: true,
                      })}
                    </p>
                    {/* What this entry actually did to the balance: a
                        reservation is held, not spent (settlement decides
                        charge or refund). */}
                    {creditTypeExplanation(txn.type) ? (
                      <p className="text-muted-foreground/80 mt-0.5 text-[11px] leading-4">
                        {creditTypeExplanation(txn.type)}
                      </p>
                    ) : null}
                  </div>
                  <div className="text-right">
                    <p
                      className={cn(
                        "font-data text-sm font-medium",
                        txn.amount >= 0 ? "text-success" : "text-foreground",
                      )}
                    >
                      {txn.amount >= 0 ? "+" : ""}
                      {txn.amount.toLocaleString()}
                    </p>
                    <p className="text-muted-foreground font-data text-xs">
                      bal {txn.balance_after.toLocaleString()}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
