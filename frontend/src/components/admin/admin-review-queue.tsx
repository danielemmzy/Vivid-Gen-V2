"use client";

import { useEffect, useState } from "react";
import {
  addAdminReviewEvidence,
  acceptAdminReviewCase,
  listAdminReviewCases,
  observeAdminReviewCaseProviderStatus,
  resolveAdminReviewCase,
  type AdminReviewCase,
  type ReviewStatus,
} from "~/actions/admin-review";
import { Button } from "~/components/ui/button";
import {
  formatReviewEvidence,
  providerReviewDecisions,
} from "~/lib/admin-review-display";
import {
  validateAdminAction,
  validateEvidenceForm,
} from "~/lib/admin-recovery-forms";
import {
  beginIdempotentAction,
  completeIdempotentAction,
} from "~/lib/idempotency-key";
import {
  validateResolutionInput,
  type ReviewDecision,
} from "~/lib/admin-review-forms";
import { Textarea } from "~/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "~/components/ui/dialog";

const STATUSES: Array<{ value: ReviewStatus; label: string }> = [
  { value: "open", label: "Open" },
  { value: "in_review", label: "In review" },
  { value: "escalated", label: "Escalated" },
  { value: "resolved", label: "Resolved" },
];

export function AdminReviewQueue({
  initialCases,
  initialNextCursor,
  canAdminister,
}: {
  initialCases: AdminReviewCase[] | null;
  initialNextCursor: string | null;
  canAdminister: boolean;
}) {
  const [cases, setCases] = useState(initialCases);
  const [nextCursor, setNextCursor] = useState(initialNextCursor);
  const [status, setStatus] = useState<ReviewStatus>("open");
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState(initialCases ? "" : "load");
  const [loadMoreError, setLoadMoreError] = useState(false);
  const [notice, setNotice] = useState("");
  const [search, setSearch] = useState("");
  const [activeSearch, setActiveSearch] = useState("");
  const [actionByCase, setActionByCase] = useState<Record<string, string>>({});
  const [evidenceByCase, setEvidenceByCase] = useState<
    Record<string, { evidence_type: string; note: string }>
  >({});
  const [mutatingCaseId, setMutatingCaseId] = useState<string | null>(null);
  const [resolveTarget, setResolveTarget] = useState<AdminReviewCase | null>(
    null,
  );

  async function load(nextStatus: ReviewStatus, nextSearch = activeSearch) {
    setLoading(true);
    setError("");
    try {
      const page = await listAdminReviewCases(nextStatus, null, nextSearch);
      setCases(page.cases);
      setNextCursor(page.next_cursor);
      setStatus(nextStatus);
      setActiveSearch(nextSearch.trim());
      setLoadMoreError(false);
    } catch {
      setError("We couldn’t load review cases. Try again.");
    } finally {
      setLoading(false);
    }
  }

  async function loadMore() {
    if (!nextCursor || loadingMore || mutatingCaseId) return;
    setLoadingMore(true);
    setLoadMoreError(false);
    try {
      const page = await listAdminReviewCases(status, nextCursor, activeSearch);
      setCases((current) => {
        if (!current) return page.cases;
        const ids = new Set(current.map((reviewCase) => reviewCase.id));
        return [
          ...current,
          ...page.cases.filter((reviewCase) => !ids.has(reviewCase.id)),
        ];
      });
      setNextCursor(page.next_cursor);
    } catch {
      setLoadMoreError(true);
    } finally {
      setLoadingMore(false);
    }
  }

  async function acceptCase(reviewCase: AdminReviewCase) {
    if (!canAdminister) return;
    const action = actionByCase[reviewCase.id]?.trim() ?? "";
    const validation = validateAdminAction(action);
    if (validation) {
      setError(validation);
      return;
    }
    setMutatingCaseId(reviewCase.id);
    setError("");
    try {
      await acceptAdminReviewCase(reviewCase.id, action);
      setNotice("Review started. This case is now in the In review queue.");
      await load(status);
    } catch {
      setError(
        "Couldn’t confirm that review action. Refresh the queue before trying again.",
      );
    } finally {
      setMutatingCaseId(null);
    }
  }

  async function addEvidence(reviewCase: AdminReviewCase) {
    const input = evidenceByCase[reviewCase.id] ?? {
      evidence_type: "investigation_note",
      note: "",
    };
    const validation = validateEvidenceForm(input.evidence_type, input.note);
    if (validation) {
      setError(validation);
      return;
    }
    setMutatingCaseId(reviewCase.id);
    setError("");
    try {
      const scope = `admin-review-evidence-${reviewCase.id}`;
      const key = await beginIdempotentAction(scope, input);
      await addAdminReviewEvidence(reviewCase.id, input, key);
      completeIdempotentAction(scope, key);
      setEvidenceByCase((current) => ({
        ...current,
        [reviewCase.id]: { evidence_type: "investigation_note", note: "" },
      }));
      setNotice("Evidence added to the case history.");
      await load(status);
    } catch {
      setError("Couldn’t save the evidence. Refresh the case before retrying.");
    } finally {
      setMutatingCaseId(null);
    }
  }

  async function resolveCase(
    reviewCase: AdminReviewCase,
    input: {
      decision: ReviewDecision;
      reason: string;
      provider_request_id: string;
    },
  ) {
    setMutatingCaseId(reviewCase.id);
    setError("");
    try {
      await resolveAdminReviewCase(reviewCase.id, input);
      setNotice("Outcome recorded. The case is now resolved.");
      setResolveTarget(null);
      await load(status);
    } catch {
      setError(
        "Couldn’t confirm the outcome. Refresh the queue before trying again.",
      );
    } finally {
      setMutatingCaseId(null);
    }
  }

  async function observeProviderStatus(reviewCase: AdminReviewCase) {
    setMutatingCaseId(reviewCase.id);
    setError("");
    try {
      const observation = await observeAdminReviewCaseProviderStatus(
        reviewCase.id,
      );
      setNotice(
        observation.resolution_eligible
          ? "Fal status was verified and recorded. Review the evidence before resolving the case."
          : observation.outcome === "provider_terminal_failure"
            ? "Fal reports a terminal failure. Credits remain held until an admin records the refund decision."
            : "Fal reports completion, but the saved output must be recovered before this case can be resolved.",
      );
      await load(status);
    } catch {
      setError(
        "Couldn’t verify the provider status. The case and held credits were left unchanged.",
      );
    } finally {
      setMutatingCaseId(null);
    }
  }

  const visibleCases = cases;

  return (
    <section className="space-y-6" aria-labelledby="provider-review-heading">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-muted-foreground text-sm">Operations</p>
          <h2
            id="provider-review-heading"
            className="font-display mt-1 text-2xl font-semibold tracking-tight"
          >
            Outcome review
          </h2>
          <p className="text-muted-foreground mt-2 max-w-2xl text-sm leading-relaxed">
            Investigate generations whose provider outcome is uncertain. This
            queue is available to authorized operations staff; only admins can
            make financial decisions. Every transition is checked by the
            backend.
          </p>
        </div>
        <label className="grid gap-1.5 text-sm">
          <span className="text-muted-foreground text-xs">Case status</span>
          <select
            className="border-border bg-background h-10 min-w-40 rounded-md border px-3"
            value={status}
            onChange={(event) => void load(event.target.value as ReviewStatus)}
            disabled={loading}
          >
            {STATUSES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
      </header>

      {error ? (
        <section
          className="border-border bg-card rounded-lg border p-5"
          aria-live="polite"
        >
          <p role="alert" className="text-sm">
            {error === "load"
              ? "Review cases aren’t available right now."
              : error}
          </p>
          <Button
            type="button"
            className="mt-3"
            onClick={() => void load(status)}
            disabled={loading}
          >
            {loading ? "Loading…" : "Try again"}
          </Button>
        </section>
      ) : null}

      {notice ? (
        <p
          className="border-border rounded-md border px-3 py-2 text-sm"
          role="status"
        >
          {notice}
        </p>
      ) : null}

      <form
        className="flex max-w-3xl flex-col gap-2 sm:flex-row sm:items-end"
        onSubmit={(event) => {
          event.preventDefault();
          void load(status, search);
        }}
      >
        <label className="grid min-w-0 flex-1 gap-1.5 text-sm">
          <span className="text-muted-foreground text-xs">
            Search all cases in this status
          </span>
          <input
            className="border-border bg-background h-10 rounded-md border px-3"
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Case, generation, user, provider, or reason"
            aria-label="Search provider review cases"
            maxLength={128}
          />
        </label>
        <Button type="submit" variant="outline" disabled={loading}>
          {loading ? "Searching…" : "Search"}
        </Button>
      </form>

      {cases?.length === 0 ? (
        <section className="rounded-lg border border-dashed p-10 text-center">
          <h2 className="font-medium">
            No {status.replaceAll("_", " ")} cases
          </h2>
          <p className="text-muted-foreground mt-1 text-sm">
            There are no cases in this queue state.
          </p>
        </section>
      ) : null}

      {(cases?.length ?? 0) > 0 && visibleCases?.length === 0 ? (
        <section className="rounded-lg border border-dashed p-6 text-center">
          <h2 className="font-medium">No matching cases</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            Try another identifier or clear the search.
          </p>
        </section>
      ) : null}

      {visibleCases?.length ? (
        <div className="space-y-3">
          {visibleCases.map((reviewCase) => (
            <article
              key={reviewCase.id}
              className="border-border bg-card rounded-lg border p-4 sm:p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h2 className="font-medium">{reviewCase.reason}</h2>
                  <p className="text-muted-foreground mt-1 text-xs">
                    Case {reviewCase.id} · Generation {reviewCase.generation_id}
                  </p>
                </div>
                <span className="rounded-full border px-2.5 py-1 text-xs capitalize">
                  {reviewCase.status.replaceAll("_", " ")}
                </span>
              </div>

              <dl className="mt-4 grid gap-x-5 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
                <Fact label="User ID" value={reviewCase.user_id} />
                <Fact
                  label="Provider"
                  value={reviewCase.provider ?? "Unknown"}
                />
                <Fact
                  label="Detected"
                  value={new Date(reviewCase.detected_at).toLocaleString()}
                />
                <Fact
                  label="Accepted by"
                  value={reviewCase.accepted_by ?? "Not yet accepted"}
                />
              </dl>

              <details className="border-border mt-4 border-t pt-3">
                <summary className="cursor-pointer text-sm font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2">
                  Review evidence and history
                </summary>
                <div className="mt-3 grid gap-4 lg:grid-cols-2">
                  <EvidenceBlock
                    title="Recorded evidence"
                    value={formatReviewEvidence(reviewCase.evidence)}
                  />
                  <EvidenceBlock
                    title="Review action and decision"
                    value={formatReviewEvidence({
                      accepted_at: reviewCase.accepted_at,
                      initial_action: reviewCase.initial_action,
                      decision: reviewCase.decision,
                    })}
                  />
                </div>
                <div className="mt-4 space-y-2">
                  <h3 className="text-sm font-medium">Case history</h3>
                  {reviewCase.events.length ? (
                    <ol className="space-y-2">
                      {reviewCase.events.map((event, index) => (
                        <li
                          key={`${event.created_at}-${index}`}
                          className="border-border rounded-md border p-3 text-sm"
                        >
                          <p className="font-medium">
                            {event.action.replaceAll("_", " ")} ·{" "}
                            {event.actor_role}
                          </p>
                          <p className="text-muted-foreground mt-1 text-xs">
                            {new Date(event.created_at).toLocaleString()} ·{" "}
                            {event.actor_id}
                          </p>
                          <pre className="text-muted-foreground mt-2 text-xs whitespace-pre-wrap">
                            {formatReviewEvidence(event.details)}
                          </pre>
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <p className="text-muted-foreground text-sm">
                      No history entries are recorded yet.
                    </p>
                  )}
                </div>
              </details>

              {reviewCase.status !== "resolved" ? (
                <div className="border-border mt-4 space-y-2 border-t pt-3">
                  <h3 className="text-sm font-medium">
                    Add investigation evidence
                  </h3>
                  <label className="grid gap-1.5 text-sm">
                    <span className="text-muted-foreground text-xs">
                      Evidence type
                    </span>
                    <input
                      className="border-border bg-background h-10 rounded-md border px-3"
                      value={
                        evidenceByCase[reviewCase.id]?.evidence_type ??
                        "investigation_note"
                      }
                      maxLength={64}
                      onChange={(event) =>
                        setEvidenceByCase((current) => ({
                          ...current,
                          [reviewCase.id]: {
                            evidence_type: event.target.value,
                            note: current[reviewCase.id]?.note ?? "",
                          },
                        }))
                      }
                      disabled={mutatingCaseId !== null || loading}
                    />
                  </label>
                  <label className="grid gap-1.5 text-sm">
                    <span className="text-muted-foreground text-xs">
                      Evidence note
                    </span>
                    <Textarea
                      value={evidenceByCase[reviewCase.id]?.note ?? ""}
                      maxLength={2000}
                      rows={2}
                      onChange={(event) =>
                        setEvidenceByCase((current) => ({
                          ...current,
                          [reviewCase.id]: {
                            evidence_type:
                              current[reviewCase.id]?.evidence_type ??
                              "investigation_note",
                            note: event.target.value,
                          },
                        }))
                      }
                      disabled={mutatingCaseId !== null || loading}
                    />
                  </label>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void addEvidence(reviewCase)}
                    disabled={mutatingCaseId !== null || loading}
                  >
                    {mutatingCaseId === reviewCase.id
                      ? "Saving evidence…"
                      : "Add evidence"}
                  </Button>
                </div>
              ) : null}

              {canAdminister && reviewCase.status === "open" ? (
                <div className="border-border mt-4 space-y-2 border-t pt-3">
                  <label className="block space-y-1.5 text-sm">
                    <span className="font-medium">Next review step</span>
                    <Textarea
                      value={actionByCase[reviewCase.id] ?? ""}
                      onChange={(event) =>
                        setActionByCase((current) => ({
                          ...current,
                          [reviewCase.id]: event.target.value,
                        }))
                      }
                      placeholder="For example: reconcile the provider request ID against the provider dashboard."
                      maxLength={1000}
                      rows={2}
                    />
                  </label>
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => void acceptCase(reviewCase)}
                    disabled={mutatingCaseId !== null || loading}
                  >
                    {mutatingCaseId === reviewCase.id
                      ? "Starting review…"
                      : "Accept case and start review"}
                  </Button>
                </div>
              ) : null}

              {canAdminister &&
              reviewCase.provider === "fal" &&
              reviewCase.status !== "resolved" ? (
                <div className="border-border mt-4 border-t pt-3">
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => void observeProviderStatus(reviewCase)}
                      disabled={mutatingCaseId !== null || loading}
                    >
                      {mutatingCaseId === reviewCase.id
                        ? "Checking Fal status…"
                        : "Check Fal status"}
                    </Button>
                    {canAdminister &&
                    (reviewCase.status === "in_review" ||
                      reviewCase.status === "escalated") &&
                    providerReviewDecisions(reviewCase.evidence).length > 0 ? (
                      <Button
                        type="button"
                        size="sm"
                        onClick={() => setResolveTarget(reviewCase)}
                        disabled={mutatingCaseId !== null || loading}
                      >
                        Resolve provider outcome…
                      </Button>
                    ) : null}
                  </div>
                  <p className="text-muted-foreground mt-2 text-xs">
                    A status check records provider evidence only. Credits
                    change only after an eligible, audited admin decision.
                  </p>
                </div>
              ) : null}
            </article>
          ))}
        </div>
      ) : null}
      {nextCursor ? (
        <div className="space-y-2">
          {loadMoreError ? (
            <p role="alert" className="text-sm">
              Couldn’t load more cases. Your current results are still
              available.
            </p>
          ) : null}
          <Button
            type="button"
            variant="outline"
            onClick={() => void loadMore()}
            disabled={loading || loadingMore || mutatingCaseId !== null}
          >
            {loadingMore
              ? "Loading more cases…"
              : loadMoreError
                ? "Try loading more"
                : "Load more cases"}
          </Button>
        </div>
      ) : null}
      <p className="text-muted-foreground text-xs">
        Showing {cases?.length ?? 0} cases from this status search. Credit
        changes occur only through the backend’s audited outcome transition.
      </p>

      <ResolveReviewDialog
        reviewCase={resolveTarget}
        busy={mutatingCaseId === resolveTarget?.id}
        onClose={() => setResolveTarget(null)}
        onConfirm={(input) =>
          resolveTarget ? resolveCase(resolveTarget, input) : Promise.resolve()
        }
      />
    </section>
  );
}

function ResolveReviewDialog({
  reviewCase,
  busy,
  onClose,
  onConfirm,
}: {
  reviewCase: AdminReviewCase | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: (input: {
    decision: ReviewDecision;
    reason: string;
    provider_request_id: string;
  }) => Promise<void>;
}) {
  const availableDecisions = reviewCase
    ? providerReviewDecisions(reviewCase.evidence)
    : [];
  const [decision, setDecision] = useState<ReviewDecision | "">("");
  const [reason, setReason] = useState("");
  const [providerRequestId, setProviderRequestId] = useState("");
  const [validation, setValidation] = useState("");

  useEffect(() => {
    if (!reviewCase) return;
    setDecision("");
    setReason("");
    setProviderRequestId("");
    setValidation("");
  }, [reviewCase?.id]);

  async function confirm() {
    if (!decision) {
      setValidation("Choose the provider outcome.");
      return;
    }
    const input = {
      decision,
      reason,
      provider_request_id: providerRequestId,
    };
    const problem = validateResolutionInput(input);
    if (problem) {
      setValidation(problem);
      return;
    }
    setValidation("");
    await onConfirm(input);
  }

  return (
    <Dialog
      open={reviewCase !== null}
      onOpenChange={(open) => {
        if (!open && !busy) onClose();
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Confirm provider outcome</DialogTitle>
          <DialogDescription>
            This decision changes the generation’s financial and processing
            state. Check the recorded evidence before confirming.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <p className="text-muted-foreground text-xs">Case {reviewCase?.id}</p>
          <label className="block space-y-1.5 text-sm">
            <span>Provider outcome</span>
            <select
              className="border-border bg-background h-10 w-full rounded-md border px-3"
              value={decision}
              onChange={(event) =>
                setDecision(event.target.value as ReviewDecision | "")
              }
              disabled={busy}
            >
              <option value="">Choose an outcome</option>
              {availableDecisions.includes("provider_not_accepted") ? (
                <option value="provider_not_accepted">
                  Provider did not accept the request
                </option>
              ) : null}
              {availableDecisions.includes("provider_accepted") ? (
                <option value="provider_accepted">
                  Provider accepted the request
                </option>
              ) : null}
              {availableDecisions.includes("provider_failed") ? (
                <option value="provider_failed">
                  Provider failed; refund remaining credits
                </option>
              ) : null}
            </select>
          </label>
          {decision === "provider_accepted" ||
          decision === "provider_failed" ? (
            <label className="block space-y-1.5 text-sm">
              <span>Confirmed provider request ID</span>
              <input
                className="border-border bg-background h-10 w-full rounded-md border px-3"
                value={providerRequestId}
                onChange={(event) => setProviderRequestId(event.target.value)}
                maxLength={255}
                disabled={busy}
              />
            </label>
          ) : null}
          <label className="block space-y-1.5 text-sm">
            <span>Decision reason</span>
            <Textarea
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              maxLength={2000}
              rows={4}
              disabled={busy}
            />
          </label>
          {decision === "provider_not_accepted" ? (
            <p className="border-border rounded-md border p-3 text-sm">
              Confirming this outcome marks the generation refunded and returns
              any remaining held credits through the backend ledger.
            </p>
          ) : decision === "provider_accepted" ? (
            <p className="border-border rounded-md border p-3 text-sm">
              Confirming resumes the generation as processing with the matched
              provider request ID. It does not issue a refund.
            </p>
          ) : decision === "provider_failed" ? (
            <p className="border-border rounded-md border p-3 text-sm">
              Confirming records the provider failure and refunds remaining held
              credits once. Vivid may absorb provider costs; this does not make
              another provider request.
            </p>
          ) : null}
          {validation ? (
            <p role="alert" className="text-destructive text-sm">
              {validation}
            </p>
          ) : null}
        </div>
        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            disabled={busy}
          >
            Cancel
          </Button>
          <Button type="button" onClick={() => void confirm()} disabled={busy}>
            {busy ? "Recording…" : "Confirm outcome"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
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

function EvidenceBlock({ title, value }: { title: string; value: string }) {
  return (
    <section>
      <h3 className="text-muted-foreground text-xs font-medium">{title}</h3>
      <pre className="bg-muted/50 mt-1 max-h-72 overflow-auto rounded-md p-3 font-mono text-xs break-words whitespace-pre-wrap">
        {value}
      </pre>
    </section>
  );
}
