"use client";

import { useState } from "react";
import {
  acceptAdminSettlementCase,
  listAdminSettlementCases,
  retryAdminSettlementRefund,
  type AdminSettlementCase,
} from "~/actions/admin-review";
import { Button } from "~/components/ui/button";
import { Textarea } from "~/components/ui/textarea";
import { formatReviewEvidence } from "~/lib/admin-review-display";
import { validateAdminAction } from "~/lib/admin-recovery-forms";

export function AdminSettlementQueue({
  initialCases,
  canAdminister,
}: {
  initialCases: AdminSettlementCase[] | null;
  canAdminister: boolean;
}) {
  const [cases, setCases] = useState(initialCases);
  const [actions, setActions] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(initialCases ? "" : "load");
  const [notice, setNotice] = useState("");

  async function refresh() {
    setBusy(true);
    setError("");
    try {
      setCases(await listAdminSettlementCases());
    } catch {
      setError("Settlement cases could not be loaded. Try again.");
    } finally {
      setBusy(false);
    }
  }

  async function acceptCase(item: AdminSettlementCase) {
    const action = actions[item.id]?.trim() ?? "";
    const validation = validateAdminAction(action);
    if (validation) {
      setError(validation);
      return;
    }
    setBusy(true);
    setError("");
    try {
      await acceptAdminSettlementCase(item.id, action);
      setNotice("Settlement review started.");
      await refresh();
    } catch {
      setError("The review action was not confirmed. Refresh before retrying.");
    } finally {
      setBusy(false);
    }
  }

  async function retryRefund(item: AdminSettlementCase) {
    const action = actions[item.id]?.trim() ?? "";
    const validation = validateAdminAction(action);
    if (validation) {
      setError(validation);
      return;
    }
    if (
      !window.confirm(
        `Retry the already-approved full refund of ${item.charged_credits} credits? This does not create a new charge.`,
      )
    )
      return;
    setBusy(true);
    setError("");
    try {
      const result = await retryAdminSettlementRefund(item.id, action);
      setNotice(
        `Refund retry finished with status: ${result.status.replaceAll("_", " ")}.`,
      );
      await refresh();
    } catch {
      setError(
        "Refund retry was not confirmed. Refresh the case before retrying.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-4" aria-labelledby="settlement-heading">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="settlement-heading" className="text-xl font-semibold">
            Production settlement recovery
          </h2>
          <p className="text-muted-foreground mt-1 text-sm">
            Inspect partial-failure cases and retry only a refund the user or
            expiry workflow already approved.
          </p>
        </div>
        <Button
          variant="outline"
          onClick={() => void refresh()}
          disabled={busy}
        >
          {busy ? "Working…" : "Refresh cases"}
        </Button>
      </header>

      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error === "load" ? "Settlement cases are unavailable." : error}
        </p>
      ) : null}
      {notice ? (
        <p
          role="status"
          className="border-border rounded-md border p-3 text-sm"
        >
          {notice}
        </p>
      ) : null}
      {cases?.length === 0 ? (
        <p className="text-muted-foreground rounded-md border border-dashed p-6 text-center text-sm">
          No production settlement cases are waiting for review.
        </p>
      ) : null}

      <div className="space-y-3">
        {cases?.map((item) => (
          <article
            key={item.id}
            className="border-border bg-card space-y-3 rounded-lg border p-4"
          >
            <div className="flex flex-wrap justify-between gap-2">
              <div>
                <h3 className="font-medium">{item.reason}</h3>
                <p className="text-muted-foreground mt-1 text-xs">
                  Case {item.id} · Production {item.production_id} · Project{" "}
                  {item.project_id}
                </p>
              </div>
              <span className="rounded-full border px-2.5 py-1 text-xs capitalize">
                {item.status.replaceAll("_", " ")}
              </span>
            </div>
            <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
              <Fact label="User" value={item.user_id} />
              <Fact
                label="Credits charged"
                value={String(item.charged_credits)}
              />
              <Fact
                label="Credits refunded"
                value={String(item.refund_credits)}
              />
              <Fact
                label="Response deadline"
                value={new Date(item.response_deadline).toLocaleString()}
              />
            </dl>
            <div className="grid gap-3 md:grid-cols-2">
              <section className="rounded-md border p-3">
                <h4 className="text-sm font-medium">
                  Saved scene references ({item.usable_outputs.length})
                </h4>
                <p className="text-muted-foreground mt-1 text-xs">
                  The stored record does not recheck object availability.
                </p>
                <ul className="mt-2 space-y-1 text-xs">
                  {item.usable_outputs.map((output, index) => (
                    <li key={`${output.generation_id ?? "scene"}-${index}`}>
                      Scene {output.scene_number ?? "—"} ·{" "}
                      {output.generation_id ?? "generation unavailable"}
                    </li>
                  ))}
                  {item.usable_outputs.length === 0 ? (
                    <li className="text-muted-foreground">
                      No scene references recorded.
                    </li>
                  ) : null}
                </ul>
              </section>
              <section className="rounded-md border p-3">
                <h4 className="text-sm font-medium">
                  Failed scenes ({item.failed_scenes.length})
                </h4>
                <ul className="mt-2 space-y-1 text-xs">
                  {item.failed_scenes.map((scene, index) => (
                    <li
                      key={`${scene.scene_number ?? scene.type ?? "failed"}-${index}`}
                    >
                      Scene {scene.scene_number ?? "—"} ·{" "}
                      {scene.reason ?? "Failure details unavailable."}
                    </li>
                  ))}
                  {item.failed_scenes.length === 0 ? (
                    <li className="text-muted-foreground">
                      No failed scene details recorded.
                    </li>
                  ) : null}
                </ul>
              </section>
            </div>
            {item.last_refund_error ? (
              <p className="text-destructive text-sm">
                Last refund attempt failed ({item.last_refund_error}).
              </p>
            ) : null}
            <details>
              <summary className="cursor-pointer text-sm font-medium">
                Settlement history ({item.events.length})
              </summary>
              <pre className="bg-muted/50 mt-2 max-h-60 overflow-auto rounded-md p-3 text-xs whitespace-pre-wrap">
                {formatReviewEvidence(item.events)}
              </pre>
            </details>
            {canAdminister && item.status !== "settled" ? (
              <div className="border-border space-y-2 border-t pt-3">
                <label className="block space-y-1 text-sm">
                  <span className="font-medium">Audited next step</span>
                  <Textarea
                    value={actions[item.id] ?? ""}
                    onChange={(event) =>
                      setActions((current) => ({
                        ...current,
                        [item.id]: event.target.value,
                      }))
                    }
                    placeholder="Describe the evidence check or refund retry reason."
                    maxLength={1000}
                    rows={2}
                    disabled={busy}
                  />
                </label>
                <div className="flex flex-wrap gap-2">
                  {["open", "escalated", "waiting_for_evidence"].includes(
                    item.status,
                  ) ? (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => void acceptCase(item)}
                      disabled={busy}
                    >
                      Accept review
                    </Button>
                  ) : null}
                  {["escalated", "in_review"].includes(item.status) &&
                  item.refund_credits === 0 &&
                  [
                    "full_refund",
                    "automatic_full_refund_after_expiry",
                  ].includes(item.user_decision ?? "") ? (
                    <Button
                      size="sm"
                      onClick={() => void retryRefund(item)}
                      disabled={busy}
                    >
                      Retry approved refund
                    </Button>
                  ) : null}
                </div>
              </div>
            ) : null}
          </article>
        ))}
      </div>
    </section>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className="mt-0.5 text-sm break-all">{value}</dd>
    </div>
  );
}
