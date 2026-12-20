"use client";

import { format } from "date-fns/format";
import { Download, Pencil } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { toast } from "sonner";
import type { GenerationResult } from "~/actions/generation";
import {
  cancelGeneration,
  getGenerationDownloadUrl,
} from "~/actions/generation";
import { updateCreationName } from "~/actions/creations";
import {
  GenerationStatusBadge,
  isInFlight,
} from "~/components/generation-status-badge";
import { Input } from "~/components/ui/input";
import { useGenerationPoll } from "~/hooks/use-generation-poll";
import { isVideoType, TYPE_LABELS } from "~/lib/generation-types";
import {
  beginGenerationTitleEdit,
  cancelGenerationTitleEdit,
  confirmGenerationTitleEdit,
  canDownloadGeneration,
  normalizeGenerationTitle,
} from "~/components/generation-detail-model";
import { GenerationCreditSummary } from "~/components/generation-credit-summary";

// gap-closure: matches backend/app/core/constants.py::GenerationStatus —
// only these states are actually cancellable server-side (see
// GenerationService.cancel); showing the button in other states would
// just produce a 400 GENERATION_NOT_CANCELLABLE.
const CANCELLABLE_STATUSES = new Set([
  "queued",
  "reserving_credits",
  "processing",
  "postprocessing",
]);

export function GenerationDetail({ initial }: { initial: GenerationResult }) {
  const { generation, replaceGeneration } = useGenerationPoll(initial);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const saveLock = useRef(false);
  const [cancelling, setCancelling] = useState(false);
  const cancelLock = useRef(false);
  const [downloading, setDownloading] = useState(false);
  const downloadLock = useRef(false);

  async function save() {
    const nextTitle = normalizeGenerationTitle(title);
    if (nextTitle === null) {
      toast.error("Enter a name for this generation.");
      return;
    }
    if (saveLock.current) return;
    saveLock.current = true;
    setSaving(true);
    try {
      const updated = await updateCreationName(generation.id, nextTitle);
      replaceGeneration(updated);
      const confirmed = confirmGenerationTitleEdit(updated.title);
      setTitle(confirmed.draft);
      setEditing(confirmed.editing);
    } catch {
      toast.error("Couldn't rename that generation.");
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  }

  async function cancel() {
    if (cancelLock.current) return;
    cancelLock.current = true;
    setCancelling(true);
    try {
      await cancelGeneration(generation.id);
      // T06: a cancellation request is not proof the provider stopped, so
      // credits are released only after a confirmed outcome.
      toast.success(
        "Cancellation requested — credits are released once the provider confirms.",
      );
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't cancel that generation.",
      );
    } finally {
      cancelLock.current = false;
      setCancelling(false);
    }
  }

  async function download() {
    if (downloadLock.current) return;
    downloadLock.current = true;
    setDownloading(true);
    try {
      const { url } = await getGenerationDownloadUrl(generation.id);
      window.location.assign(url);
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't prepare this download.",
      );
    } finally {
      downloadLock.current = false;
      setDownloading(false);
    }
  }

  return (
    <div className="studio-workspace">
      <div className="studio-workspace-head">
        <div className="studio-workspace-ident">
          <span className="studio-workspace-state">
            <span className="studio-stat-dot" aria-hidden="true" />
            {generation.status.replaceAll("_", " ")}
          </span>
          <span className="studio-workspace-sep">/</span>
          <span className="studio-workspace-code">
            {generation.id.slice(0, 8).toUpperCase()}
          </span>
          <div className="min-w-0">
            {editing ? (
              <div className="flex items-center gap-2">
                <Input
                  aria-label="Generation name"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  autoFocus
                  maxLength={200}
                  onKeyDown={(e) => e.key === "Enter" && void save()}
                  className="max-w-sm normal-case"
                />
                <button
                  type="button"
                  onClick={() => void save()}
                  disabled={saving || !title.trim()}
                  className="studio-ws-btn is-primary"
                >
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const cancelled = cancelGenerationTitleEdit(generation.title);
                    setTitle(cancelled.draft);
                    setEditing(cancelled.editing);
                  }}
                  className="studio-ws-btn"
                >
                  Cancel
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => {
                  const opened = beginGenerationTitleEdit(generation.title);
                  setTitle(opened.draft);
                  setEditing(opened.editing);
                }}
                className="group flex items-center gap-2 text-left normal-case"
              >
                <h1 className="font-display truncate text-lg leading-[22px] font-semibold tracking-tight">
                  {generation.title ??
                    TYPE_LABELS[generation.type] ??
                    generation.type}
                </h1>
                <Pencil className="text-muted-foreground size-4 opacity-0 group-hover:opacity-100" />
              </button>
            )}
            <span className="studio-group-sub">
              {TYPE_LABELS[generation.type] ?? generation.type} ·{" "}
              {generation.model_id}
            </span>
          </div>
        </div>
        <div className="studio-workspace-actions">
          {canDownloadGeneration(generation.status, generation.output_url) ? (
            <button
              type="button"
              onClick={() => void download()}
              disabled={downloading}
              aria-busy={downloading}
              className="studio-ws-btn"
            >
              <Download aria-hidden="true" className="size-4" />
              {downloading ? "Preparing…" : "Download"}
            </button>
          ) : null}
          <GenerationStatusBadge
            status={generation.status}
            errorCode={generation.error_code}
          />
          {CANCELLABLE_STATUSES.has(generation.status) && (
            <button
              type="button"
              onClick={() => void cancel()}
              disabled={cancelling}
              aria-busy={cancelling}
              className="studio-ws-btn"
            >
              {cancelling ? "Cancelling…" : "Cancel"}
            </button>
          )}
          <Link href="/create" className="studio-ws-btn is-primary">
            New generation
          </Link>
        </div>
      </div>

      <div className="studio-workspace-grid">
        <div className="studio-workspace-scenes">
          <div className="studio-card is-tight overflow-hidden p-0">
            {generation.status === "cancellation_requested" && (
              <div className="studio-notice" role="status" style={{ margin: "12px" }}>
                {generation.cancellation_status === "under_review"
                  ? generation.cancellation_under_review_at &&
                    Date.now() -
                      Date.parse(generation.cancellation_under_review_at) >=
                      24 * 60 * 60 * 1000
                    ? "Your cancellation is still under review after one day. Credits remain on hold while Vivid confirms the provider outcome."
                    : "Cancellation is taking longer than expected. Vivid is reviewing the provider outcome; your credits remain on hold."
                  : generation.cancellation_resolution === "rejected"
                    ? "The provider could not cancel this job. It may still finish; credits remain on hold until the final outcome is known."
                    : generation.cancellation_resolution === "unsupported"
                      ? "This provider does not support cancellation for this job. It may still finish; credits remain on hold until the final outcome is known."
                      : generation.cancellation_resolution === "accepted"
                        ? "The provider received the cancellation request. We are waiting for its final confirmation; credits remain on hold."
                        : "Cancellation was requested. Your credits remain on hold until the provider confirms the outcome."}
              </div>
            )}
            {generation.status === "completed" && generation.output_url ? (
              isVideoType(generation.type) ? (
                <video
                  src={generation.output_url}
                  controls
                  className="aspect-video w-full bg-black object-contain"
                />
              ) : (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={generation.output_url}
                  alt=""
                  className="w-full bg-black object-contain"
                />
              )
            ) : generation.status === "failed" ? (
              <div className="studio-empty-panel m-3 border-0">
                <span className="studio-empty-icon">
                  <Download aria-hidden="true" className="size-5" />
                </span>
                <p className="text-destructive mt-3 text-sm font-medium">
                  This generation couldn’t be completed.
                </p>
                <p className="text-muted-foreground mx-auto mt-1 max-w-md text-[12px] leading-[18px]">
                  Check your credit history for the final result. Any refund or
                  release appears there after it is confirmed.
                </p>
                <Link href="/credits" className="studio-action-btn mt-3">
                  View credit history
                </Link>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-3 py-20 text-center">
                <GenerationStatusBadge
                  status={generation.status}
                  errorCode={generation.error_code}
                />
                {isInFlight(generation.status) && (
                  <p className="text-muted-foreground max-w-md text-[12px] leading-[18px]">
                    {generation.error_code === "PROVIDER_OUTCOME_UNKNOWN"
                      ? "Vivid is checking whether the provider accepted this request. Your credits remain on hold; it will not be retried automatically."
                      : "This updates automatically — no need to refresh."}
                  </p>
                )}
              </div>
            )}
          </div>
          <GenerationCreditSummary generation={generation} />
        </div>

        <aside className="studio-workspace-rail">
          <section className="studio-card is-tight">
            <div className="studio-card-head">
              <h2 className="studio-card-title">Details</h2>
              <span className="studio-card-badge">
                {generation.status.replaceAll("_", " ")}
              </span>
            </div>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
              <Field
                label="Type"
                value={TYPE_LABELS[generation.type] ?? generation.type}
              />
              <Field label="Model" value={generation.model_id} mono />
              {generation.duration_seconds != null && (
                <Field
                  label="Duration"
                  value={`${generation.duration_seconds}s`}
                  mono
                />
              )}
              {generation.resolution && (
                <Field
                  label="Resolution"
                  value={generation.resolution}
                  mono
                />
              )}
              {generation.aspect_ratio && (
                <Field label="Aspect" value={generation.aspect_ratio} mono />
              )}
              <Field
                label="Created"
                value={
                  generation.created_at
                    ? format(
                        new Date(generation.created_at),
                        "MMM d, yyyy · h:mm a",
                      )
                    : "—"
                }
              />
            </dl>
          </section>
        </aside>
      </div>
    </div>
  );
}

function Field({
  label,
  value,
  mono,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div>
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className={mono ? "font-data text-sm" : "text-sm"}>{value}</dd>
    </div>
  );
}
