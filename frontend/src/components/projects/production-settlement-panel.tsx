"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import {
  getProductionSettlement,
  requestProductionSettlementRefund,
} from "~/actions/productions";
import type { ProductionSettlement } from "~/actions/productions";
import { Button } from "~/components/ui/button";
import { productionRefundStatusCopy } from "~/components/generation-credit-summary-model";

export function ProductionSettlementPanel({
  productionId,
}: {
  productionId: string;
}) {
  const [settlement, setSettlement] = useState<ProductionSettlement | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const result = await getProductionSettlement(productionId);
      setSettlement(result.settlement);
      setError(null);
    } catch {
      setError(
        "We couldn’t load the production’s credit resolution. Try again.",
      );
    } finally {
      setLoading(false);
    }
  }, [productionId]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 10_000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  async function requestRefund() {
    if (
      busy ||
      !window.confirm(
        `Refund ${settlement?.charged_credits ?? 0} credits for this production? Your completed scenes will stay available.`,
      )
    )
      return;
    setBusy(true);
    try {
      const result = await requestProductionSettlementRefund(productionId);
      await refresh();
      toast.success(
        result.status === "settled" ? "Credits refunded" : "Refund processing",
      );
    } catch {
      toast.error(
        "The refund choice could not be saved. Refresh and try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (loading || (!settlement && !error)) return null;
  if (error) {
    return (
      <section
        className="border-destructive/40 bg-card rounded-xl border p-5"
        aria-live="polite"
      >
        <h2 className="font-medium">Credit resolution</h2>
        <p className="text-muted-foreground mt-2 text-sm">{error}</p>
        <Button
          className="mt-4"
          size="sm"
          variant="outline"
          onClick={() => void refresh()}
        >
          Try again
        </Button>
      </section>
    );
  }
  if (!settlement) return null;

  const pendingRefund = productionRefundStatusCopy(settlement.status);
  const settled = settlement.status === "settled";
  return (
    <section
      className="bg-card rounded-xl border border-amber-500/30 p-5"
      aria-live="polite"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="font-medium">Some production work didn’t finish</h2>
          <p className="text-muted-foreground mt-2 max-w-2xl text-sm">
            {settlement.usable_outputs.length} completed{" "}
            {settlement.usable_outputs.length === 1 ? "scene is" : "scenes are"}{" "}
            still available in this project. No partial price is published for
            this production, so we won’t guess what to charge.
          </p>
        </div>
        <p className="shrink-0 text-sm font-medium">
          {settlement.charged_credits} credits charged
        </p>
      </div>
      {settled ? (
        <p className="mt-4 text-sm text-emerald-500">
          {settlement.refund_credits} credits refunded. Your completed scenes
          remain available.
        </p>
      ) : pendingRefund ? (
        <p className="text-muted-foreground mt-4 text-sm" role="status">
          <span className="font-medium">{pendingRefund.label}.</span>{" "}
          {pendingRefund.message}
        </p>
      ) : (
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button
            size="sm"
            onClick={() => void requestRefund()}
            disabled={busy}
          >
            {busy
              ? "Saving choice…"
              : `Refund ${settlement.charged_credits} credits`}
          </Button>
          <p className="text-muted-foreground text-xs">
            If you don’t choose within 7 days, these credits are automatically
            refunded. Completed scenes stay in your project.
          </p>
        </div>
      )}
      {!settled && settlement.reminders.length > 0 && (
        <p className="text-muted-foreground mt-3 text-xs" role="status">
          {settlement.reminders.at(-1)?.action === "user_reminder_day_6"
            ? "Reminder: this refund choice expires in about one day."
            : "Reminder: your production refund choice is still waiting."}
        </p>
      )}
    </section>
  );
}
