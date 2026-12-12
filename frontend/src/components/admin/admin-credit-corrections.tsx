"use client";

import { useState } from "react";
import {
  approveCreditCorrection,
  listCreditCorrectionEvents,
  listCreditCorrections,
  rejectCreditCorrection,
  requestCreditCorrection,
  type CreditCorrection,
  type CreditCorrectionEvent,
} from "~/actions/admin-review";
import { Button } from "~/components/ui/button";
import { Textarea } from "~/components/ui/textarea";
import {
  beginIdempotentAction,
  completeIdempotentAction,
} from "~/lib/idempotency-key";
import { formatReviewEvidence } from "~/lib/admin-review-display";
import { validateCreditCorrectionForm } from "~/lib/admin-recovery-forms";
import { matchesAdminQueueSearch } from "~/lib/admin-queue-filter";

export function AdminCreditCorrections({
  initialCorrections,
  currentAdminId,
}: {
  initialCorrections: CreditCorrection[] | null;
  currentAdminId: string;
}) {
  const [corrections, setCorrections] = useState(initialCorrections);
  const [status, setStatus] = useState<CreditCorrection["status"]>("pending");
  const [sourceId, setSourceId] = useState("");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [rejectReasons, setRejectReasons] = useState<Record<string, string>>(
    {},
  );
  const [events, setEvents] = useState<Record<string, CreditCorrectionEvent[]>>(
    {},
  );
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState(initialCorrections ? "" : "load");
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");

  async function load(next = status) {
    setBusyId("list");
    setError("");
    try {
      setCorrections(await listCreditCorrections(next));
      setStatus(next);
    } catch {
      setError("Credit correction requests could not be loaded. Try again.");
    } finally {
      setBusyId(null);
    }
  }

  async function createCorrection(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const validation = validateCreditCorrectionForm(sourceId, amount, reason);
    if (validation) {
      setError(validation);
      return;
    }
    const numericAmount = Number(amount);
    const payload = {
      source_transaction_id: sourceId.trim(),
      amount: numericAmount,
      reason: reason.trim(),
    };
    setBusyId("create");
    setError("");
    try {
      const key = await beginIdempotentAction(
        "admin-credit-correction",
        payload,
      );
      const result = await requestCreditCorrection(payload, key);
      completeIdempotentAction("admin-credit-correction", key);
      setSourceId("");
      setAmount("");
      setReason("");
      setNotice(
        result.created
          ? "Correction request recorded. A different admin must approve it."
          : "The matching correction request already exists.",
      );
      await load("pending");
    } catch {
      setError(
        "Correction request failed. The same request can be safely retried.",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function approve(item: CreditCorrection) {
    if (item.requested_by === currentAdminId) return;
    setBusyId(item.id);
    setError("");
    try {
      await approveCreditCorrection(item.id);
      setNotice(
        "A second admin approved the correction; the backend recorded the ledger entry.",
      );
      await load(status);
    } catch {
      setError(
        "Approval was not confirmed. Refresh the request before trying again.",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function reject(item: CreditCorrection) {
    const why = rejectReasons[item.id]?.trim() ?? "";
    if (why.length < 12) {
      setError("Enter a rejection reason of at least 12 characters.");
      return;
    }
    setBusyId(item.id);
    setError("");
    try {
      await rejectCreditCorrection(item.id, why);
      setNotice("Correction request rejected and recorded.");
      await load(status);
    } catch {
      setError(
        "Rejection was not confirmed. Refresh the request before trying again.",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function toggleHistory(item: CreditCorrection) {
    if (expandedId === item.id) {
      setExpandedId(null);
      return;
    }
    setExpandedId(item.id);
    if (events[item.id]) return;
    setBusyId(item.id);
    try {
      const history = await listCreditCorrectionEvents(item.id);
      setEvents((current) => ({ ...current, [item.id]: history }));
    } catch {
      setError("Correction history could not be loaded.");
    } finally {
      setBusyId(null);
    }
  }

  const visibleCorrections = corrections?.filter((item) =>
    matchesAdminQueueSearch(
      search,
      item.id,
      item.user_id,
      item.source_transaction_id,
      item.requested_by,
      item.approved_by,
      item.reason,
      String(item.amount),
    ),
  );

  return (
    <section className="space-y-4" aria-labelledby="corrections-heading">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="corrections-heading" className="text-xl font-semibold">
            Two-admin credit corrections
          </h2>
          <p className="text-muted-foreground mt-1 max-w-3xl text-sm">
            Requests reverse a bounded amount from an existing settled ledger
            entry. The requesting admin cannot approve or reject their own
            request.
          </p>
        </div>
        <label className="grid gap-1 text-sm">
          <span className="text-muted-foreground text-xs">Request status</span>
          <select
            className="border-border bg-background h-10 rounded-md border px-3"
            value={status}
            onChange={(event) =>
              void load(event.target.value as CreditCorrection["status"])
            }
            disabled={busyId !== null}
          >
            <option value="pending">Pending</option>
            <option value="applied">Applied</option>
            <option value="rejected">Rejected</option>
          </select>
        </label>
      </header>

      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error === "load" ? "Correction requests are unavailable." : error}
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

      <form
        onSubmit={(event) => void createCorrection(event)}
        className="border-border bg-card grid gap-3 rounded-lg border p-4 sm:grid-cols-2"
      >
        <h3 className="font-medium sm:col-span-2">Request a correction</h3>
        <label className="grid gap-1.5 text-sm sm:col-span-2">
          <span>Settled credit transaction ID</span>
          <input
            className="border-border bg-background h-10 rounded-md border px-3"
            value={sourceId}
            onChange={(event) => setSourceId(event.target.value)}
            maxLength={128}
            disabled={busyId !== null}
            required
          />
        </label>
        <label className="grid gap-1.5 text-sm">
          <span>Correction amount in credits</span>
          <input
            className="border-border bg-background h-10 rounded-md border px-3"
            type="number"
            step="1"
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            disabled={busyId !== null}
            required
          />
        </label>
        <p className="text-muted-foreground self-end text-xs">
          Use the opposite sign from the settled entry. The backend enforces the
          maximum reversible amount.
        </p>
        <label className="grid gap-1.5 text-sm sm:col-span-2">
          <span>Reason</span>
          <Textarea
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            minLength={12}
            maxLength={2000}
            rows={3}
            disabled={busyId !== null}
            required
          />
        </label>
        <div className="sm:col-span-2">
          <Button type="submit" disabled={busyId !== null}>
            {busyId === "create" ? "Recording request…" : "Request correction"}
          </Button>
        </div>
      </form>

      <label className="grid max-w-xl gap-1.5 text-sm">
        <span className="text-muted-foreground text-xs">
          Search loaded requests
        </span>
        <input
          className="border-border bg-background h-10 rounded-md border px-3"
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Request, user, source transaction, or reason"
          aria-label="Search loaded credit correction requests"
        />
        <span className="text-muted-foreground text-xs">
          Search covers up to 50 requests returned for this status.
        </span>
      </label>

      {corrections?.length === 0 ? (
        <p className="text-muted-foreground rounded-md border border-dashed p-6 text-center text-sm">
          No {status} correction requests.
        </p>
      ) : null}
      {(corrections?.length ?? 0) > 0 &&
      visibleCorrections?.length === 0 ? (
        <p className="text-muted-foreground rounded-md border border-dashed p-6 text-center text-sm">
          No loaded correction requests match this search.
        </p>
      ) : null}
      <div className="space-y-3">
        {visibleCorrections?.map((item) => (
          <article
            key={item.id}
            className="border-border bg-card space-y-3 rounded-lg border p-4"
          >
            <div className="flex flex-wrap justify-between gap-2">
              <div>
                <h3 className="font-medium">
                  {item.amount > 0 ? "+" : ""}
                  {item.amount} credits · {item.status}
                </h3>
                <p className="text-muted-foreground mt-1 text-xs">
                  {item.id} · user {item.user_id}
                </p>
              </div>
              <span className="text-muted-foreground text-xs">
                {new Date(item.requested_at).toLocaleString()}
              </span>
            </div>
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              <Fact
                label="Source transaction"
                value={item.source_transaction_id}
              />
              <Fact label="Requested by" value={item.requested_by} />
              <Fact
                label="Approved by"
                value={item.approved_by ?? "Not approved"}
              />
              <Fact
                label="Ledger result"
                value={item.applied_transaction_id ?? "Not applied"}
              />
            </dl>
            <p className="text-sm">{item.reason}</p>
            {expandedId === item.id ? (
              <pre className="bg-muted/50 max-h-60 overflow-auto rounded-md p-3 text-xs whitespace-pre-wrap">
                {formatReviewEvidence(events[item.id] ?? [])}
              </pre>
            ) : null}
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => void toggleHistory(item)}
                disabled={busyId !== null}
              >
                {expandedId === item.id ? "Hide history" : "View audit history"}
              </Button>
              {status === "pending" ? (
                item.requested_by === currentAdminId ? (
                  <p className="text-muted-foreground self-center text-xs">
                    A different admin must review this request.
                  </p>
                ) : (
                  <>
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => void approve(item)}
                      disabled={busyId !== null}
                    >
                      {busyId === item.id ? "Recording…" : "Approve and apply"}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        setRejectReasons((current) => ({
                          ...current,
                          [item.id]: current[item.id] ?? "",
                        }))
                      }
                      disabled={busyId !== null}
                    >
                      Reject…
                    </Button>
                  </>
                )
              ) : null}
            </div>
            {status === "pending" &&
            item.requested_by !== currentAdminId &&
            rejectReasons[item.id] !== undefined ? (
              <div className="space-y-2">
                <label className="grid gap-1.5 text-sm">
                  <span>Rejection reason</span>
                  <Textarea
                    value={rejectReasons[item.id]}
                    onChange={(event) =>
                      setRejectReasons((current) => ({
                        ...current,
                        [item.id]: event.target.value,
                      }))
                    }
                    minLength={12}
                    maxLength={2000}
                    rows={2}
                    disabled={busyId !== null}
                  />
                </label>
                <Button
                  type="button"
                  size="sm"
                  variant="destructive"
                  onClick={() => void reject(item)}
                  disabled={busyId !== null}
                >
                  Confirm rejection
                </Button>
              </div>
            ) : null}
          </article>
        ))}
      </div>
      <p className="text-muted-foreground text-xs">
        Up to 50 requests are shown. Credit balance changes only when the
        backend accepts a distinct-admin approval.
      </p>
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
