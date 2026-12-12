import Link from "next/link";
import type { GenerationResult } from "~/actions/generation";
import { Coins } from "lucide-react";
import { summarizeGenerationCredits } from "~/components/generation-credit-summary-model";

export function GenerationCreditSummary({
  generation,
}: {
  generation: GenerationResult;
}) {
  const summary = summarizeGenerationCredits(generation);
  const underReview = generation.error_code === "PROVIDER_OUTCOME_UNKNOWN";

  return (
    <section
      className="border-border bg-card space-y-4 rounded-xl border p-4 sm:p-5"
      aria-labelledby="generation-credit-status-heading"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <Coins
            className="text-muted-foreground mt-0.5 size-4"
            aria-hidden="true"
          />
          <div>
            <h2
              id="generation-credit-status-heading"
              className="text-sm font-semibold"
            >
              Credit status
            </h2>
            <p className="text-muted-foreground mt-1 text-xs">
              {underReview
                ? "Provider outcome under review; no automatic retry is being made."
                : summary.settled
                  ? "This generation’s credit reservation is settled."
                  : "The unused part of this reservation stays on hold until the generation settles."}
            </p>
          </div>
        </div>
        <span className="rounded-full border px-2.5 py-1 text-xs">
          {underReview
            ? "Under review"
            : summary.settled
              ? "Settled"
              : "Credits on hold"}
        </span>
      </div>

      <dl className="grid gap-2 sm:grid-cols-3">
        <CreditAmount label="Reserved" amount={summary.reserved} />
        <CreditAmount label="Charged" amount={summary.charged} />
        <CreditAmount
          label={summary.settled ? "Currently held" : "On hold now"}
          amount={summary.held}
        />
      </dl>

      <p className="text-muted-foreground text-xs">
        {summary.settled
          ? "The final charge and any released credits are recorded in your credit activity."
          : "A cancellation request does not release held credits until the provider confirms the final outcome."}{" "}
        <Link
          href="/credits"
          className="text-foreground underline underline-offset-4"
        >
          View credit activity
        </Link>
      </p>
    </section>
  );
}

function CreditAmount({ label, amount }: { label: string; amount: number }) {
  return (
    <div className="border-border rounded-md border p-3">
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className="font-data mt-1 text-sm font-medium">
        {amount.toLocaleString()} credits
      </dd>
    </div>
  );
}
