/* eslint-disable @typescript-eslint/no-unsafe-call */
"use client";

import { useRef, useState } from "react";
import { Coins, Loader2, ShoppingCart } from "lucide-react";
import { toast } from "sonner";
import { authClient } from "~/lib/auth-client";
import type { CreditPackage } from "~/actions/credits";
import { Button } from "~/components/ui/button";

export function TopUpOptions({
  packages,
  configured,
  message,
}: {
  packages: CreditPackage[];
  configured: boolean;
  message: string | null;
}) {
  const [pending, setPending] = useState<string | null>(null);
  const checkoutInFlight = useRef(false);
  async function checkout(key: string, productId: string) {
    if (checkoutInFlight.current) return;
    checkoutInFlight.current = true;
    setPending(key);
    try {
      await authClient.checkout({ products: [productId] });
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Couldn't start checkout. Please try again.",
      );
    } finally {
      checkoutInFlight.current = false;
      setPending(null);
    }
  }

  if (!configured || packages.length === 0)
    return (
      <div className="studio-empty-panel" role="status">
        <span className="studio-empty-icon" aria-hidden="true">
          <Coins className="size-5" />
        </span>
        <p className="text-foreground mt-4 text-base font-medium">
          Credit packs are not available yet
        </p>
        <p className="text-muted-foreground mx-auto mt-2 max-w-md text-[13px] leading-relaxed">
          {message ??
            "Pack quantities, launch currency and checkout products must be configured before credits can be purchased."}
        </p>
      </div>
    );
  return (
    <div className="studio-pack-grid">
      {packages.map((pack) => (
        <article
          key={pack.key}
          className={`studio-pack-card${pack.key === "medium" ? " is-featured" : ""}`}
        >
          <div className="studio-pack-head">
            <span className="studio-pack-icon" aria-hidden="true">
              <Coins className="size-4" />
            </span>
            <p className="studio-pack-title">{pack.title}</p>
            {pack.key === "medium" ? (
              <span className="studio-pack-tag">Best value</span>
            ) : null}
          </div>
          <p className="studio-pack-credits">
            {pack.credits}
            <span>credits</span>
          </p>
          <p className="studio-pack-note">
            {pack.price_usd > 0
              ? `$${pack.price_usd.toFixed(2)} · `
              : "Price shown at checkout · "}
            {pack.key === "small"
              ? "Try a few creations"
              : pack.key === "medium"
                ? "More room to iterate"
                : "For bigger production days"}
          </p>
          <Button
            className="mt-4 w-full"
            variant={pack.key === "medium" ? "default" : "outline"}
            disabled={pending !== null}
            onClick={() => void checkout(pack.key, pack.product_id)}
          >
            {pending === pack.key ? (
              <Loader2 className="mr-2 size-4 animate-spin" />
            ) : (
              <ShoppingCart className="mr-2 size-4" />
            )}
            {pending === pack.key ? "Opening checkout…" : "Top up credits"}
          </Button>
          <p className="studio-pack-foot">
            Receipt and tax details are issued by the payment provider in the
            currency shown at checkout.
          </p>
        </article>
      ))}
    </div>
  );
}
