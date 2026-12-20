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
import { matchesAdminQueueSearch } from "~/lib/admin-queue-filter";

const SETTLEMENT_STATUSES = [
  "all",
  "awaiting_user_choice",
  "open",
  "in_review",
  "waiting_for_evidence",
  "refund_processing",
  "escalated",
  "settled",
] as const;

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
  const [status, setStatus] =
    useState<(typeof SETTLEMENT_STATUSES)[number]>("all");
  const [search, setSearch] = useState("");

  async function refresh(nextStatus = status) {
    setBusy(true);
    setError("");
    try {
      setCases(
        await listAdminSettlementCases(
          nextStatus === "all" ? undefined : nextStatus,
        ),
      );
      setStatus(nextStatus);
    } catch {
      setError("Settlement cases could not be loaded. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const visibleCases = cases?.filter((item) =>
    matchesAdminQueueSearch(
      search,
      item.id,
      item.production_id,
      item.project_id,
      item.user_id,
      item.status,
      item.reason,
      item.accepted_by,
    ),
  );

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
    <section className="studio-ledger" aria-labelledby="settlement-heading">
      <header className="studio-ledger-head">
        <div>
          <p className="studio-kicker">
            Operations <span aria-hidden="true">/</span> Settlement ledger
          </p>
          <h2 id="settlement-heading" className="studio-page-title">
            Production settlement recovery
            {cases ? (
              <span className="studio-page-count">{cases.length} loaded</span>
            ) : null}
          </h2>
          <p className="studio-page-sub">
            Inspect partial-failure cases and retry only a refund the user or
            expiry workflow already approved.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <label className="grid gap-1.5 text-sm">
            <span className="studio-field-label">Case status</span>
            <select
              className="studio-select"
              value={status}
              onChange={(event) =>
                void refresh(
                  event.target.value as (typeof SETTLEMENT_STATUSES)[number],
                )
              }
              disabled={busy}
            >
              {SETTLEMENT_STATUSES.map((option) => (
                <option key={option} value={option}>
                  {option === "all"
                    ? "All statuses"
                    : option.replaceAll("_", " ")}
                </option>
              ))}
            </select>
          </label>
          <Button
            variant="outline"
            onClick={() => void refresh()}
            disabled={busy}
          >
            {busy ? "Loading…" : "Refresh cases"}
          </Button>
        </div>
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
      <label className="grid max-w-xl gap-1.5 text-sm">
        <span className="studio-field-label">Search loaded settlements</span>
        <input
          className="studio-select"
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Case, production, project, user, or reason"
          aria-label="Search loaded production settlement cases"
        />
        <span className="text-muted-foreground text-xs">
          Search covers the 50 cases returned for this status.
        </span>
      </label>

      {cases?.length === 0 ? (
        <div className="studio-empty-panel" role="status">
          <p className="text-foreground text-base font-medium">
            No production settlement cases are waiting for review
          </p>
          <p className="text-muted-foreground mx-auto mt-2 max-w-md text-[13px]">
            Every charged generation has a settled ledger entry.
          </p>
        </div>
      ) : null}
      {(cases?.length ?? 0) > 0 && visibleCases?.length === 0 ? (
        <div className="studio-empty-panel" role="status">
          <p className="text-foreground text-base font-medium">
            No loaded settlement cases match this search
          </p>
          <p className="text-muted-foreground mx-auto mt-2 max-w-md text-[13px]">
            Clear the search or switch status to see the other loaded cases.
          </p>
        </div>
      ) : null}

      <div className="studio-ledger-rows">
        {visibleCases?.map((item) => (
          <article key={item.id} className="studio-ledger-row">
            <div className="studio-ledger-row-head">
              <div>
                <h3 className="studio-ledger-title">{item.reason}</h3>
                <p className="studio-ledger-meta">
                  Case {item.id} · Production {item.production_id} · Project{" "}
                  {item.project_id}
                </p>
              </div>
              <span className={`studio-ledger-status is-${item.status}`}>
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
                label="Review owner"
                value={item.accepted_by ?? "Unassigned"}
              />
              <Fact
                label="Review started"
                value={
                  item.accepted_at
                    ? new Date(item.accepted_at).toLocaleString()
                    : "Not started"
                }
              />
              {item.escalated_at ? (
                <Fact
                  label="Escalated at"
                  value={new Date(item.escalated_at).toLocaleString()}
                />
              ) : null}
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
    <div className="studio-ledger-fact">
      <dt className="studio-field-label">{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}
