"use client";

import { useState } from "react";
import type {
  AdminReviewCase,
  AdminSettlementCase,
  CreditCorrection,
} from "~/actions/admin-review";
import { AdminCreditCorrections } from "~/components/admin/admin-credit-corrections";
import { AdminReviewQueue } from "~/components/admin/admin-review-queue";
import { AdminSettlementQueue } from "~/components/admin/admin-settlement-queue";
import { Button } from "~/components/ui/button";

type Section = "provider" | "settlements" | "corrections";

export function AdminRecoveryWorkspace({
  initialCases,
  initialNextCursor,
  initialSettlements,
  initialCorrections,
  canAdminister,
  currentAdminId,
}: {
  initialCases: AdminReviewCase[] | null;
  initialNextCursor: string | null;
  initialSettlements: AdminSettlementCase[] | null;
  initialCorrections: CreditCorrection[] | null;
  canAdminister: boolean;
  currentAdminId: string;
}) {
  const [section, setSection] = useState<Section>("provider");
  return (
    <main className="mx-auto max-w-6xl space-y-6 px-5 py-8 sm:px-8">
      <header>
        <p className="text-muted-foreground text-sm">Operations</p>
        <h1 className="font-display mt-1 text-3xl font-semibold tracking-tight">
          Financial and provider recovery
        </h1>
        <p className="text-muted-foreground mt-2 max-w-3xl text-sm leading-relaxed">
          Investigate uncertain provider outcomes, monitor approved production
          refunds, and review auditable credit correction requests. Only admins
          can make financial decisions.
        </p>
      </header>
      <nav
        className="border-border flex flex-wrap gap-2 border-b pb-3"
        aria-label="Recovery queues"
      >
        <Button
          type="button"
          variant={section === "provider" ? "default" : "outline"}
          aria-pressed={section === "provider"}
          onClick={() => setSection("provider")}
        >
          Provider outcomes
        </Button>
        <Button
          type="button"
          variant={section === "settlements" ? "default" : "outline"}
          aria-pressed={section === "settlements"}
          onClick={() => setSection("settlements")}
        >
          Production refunds
        </Button>
        {canAdminister ? (
          <Button
            type="button"
            variant={section === "corrections" ? "default" : "outline"}
            aria-pressed={section === "corrections"}
            onClick={() => setSection("corrections")}
          >
            Credit corrections
          </Button>
        ) : null}
      </nav>
      {section === "provider" ? (
        <AdminReviewQueue
          initialCases={initialCases}
          initialNextCursor={initialNextCursor}
          canAdminister={canAdminister}
        />
      ) : null}
      {section === "settlements" ? (
        <AdminSettlementQueue
          initialCases={initialSettlements}
          canAdminister={canAdminister}
        />
      ) : null}
      {canAdminister && section === "corrections" ? (
        <AdminCreditCorrections
          initialCorrections={initialCorrections}
          currentAdminId={currentAdminId}
        />
      ) : null}
    </main>
  );
}
