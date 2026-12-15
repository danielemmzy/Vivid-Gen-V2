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
import { Button } from "~/components/ui/button";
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
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          {editing ? (
            <div className="flex items-center gap-2">
              <Input
                aria-label="Generation name"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                autoFocus
                maxLength={200}
                onKeyDown={(e) => e.key === "Enter" && void save()}
                className="font-display max-w-sm text-xl"
              />
              <Button
                size="sm"
                onClick={() => void save()}
                disabled={saving || !title.trim()}
              >
                Save
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  const cancelled = cancelGenerationTitleEdit(generation.title);
                  setTitle(cancelled.draft);
                  setEditing(cancelled.editing);
                }}
              >
                Cancel
              </Button>
            </div>
          ) : (
            <button
              onClick={() => {
                const opened = beginGenerationTitleEdit(generation.title);
                setTitle(opened.draft);
                setEditing(opened.editing);
              }}
              className="group flex items-center gap-2 text-left"
            >
              <h1 className="font-display truncate text-2xl font-semibold">
                {generation.title ??
                  TYPE_LABELS[generation.type] ??
                  generation.type}
              </h1>
              <Pencil className="text-muted-foreground size-4 opacity-0 group-hover:opacity-100" />
            </button>
          )}
        </div>
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
          {canDownloadGeneration(generation.status, generation.output_url) ? (
            <Button
              size="sm"
              variant="outline"
              onClick={() => void download()}
              disabled={downloading}
              aria-busy={downloading}
            >
              <Download aria-hidden="true" className="size-4" />
              {downloading ? "Preparing download…" : "Download"}
            </Button>
          ) : null}
          <GenerationStatusBadge
            status={generation.status}
            errorCode={generation.error_code}
          />
          {CANCELLABLE_STATUSES.has(generation.status) && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => void cancel()}
              disabled={cancelling}
              aria-busy={cancelling}
            >
              {cancelling ? "Cancelling\u2026" : "Cancel"}
            </Button>
          )}
        </div>
      </div>

      <div className="bg-muted overflow-hidden rounded-xl border">
        {generation.status === "cancellation_requested" && (
          <div
            className="border-b bg-amber-500/10 px-4 py-3 text-sm"
            role="status"
          >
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
              className="max-h-[60vh] w-full"
            />
          ) : (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={generation.output_url}
              alt=""
              className="max-h-[60vh] w-full object-contain"
            />
          )
        ) : generation.status === "failed" ? (
          <div className="flex flex-col items-center gap-2 py-20 text-center">
            <p className="text-destructive text-sm font-medium">
              This generation couldn’t be completed.
            </p>
            <p className="text-muted-foreground max-w-md text-sm">
              Check your credit history for the final result. Any refund or
              release appears there after it is confirmed.
            </p>
            <Button asChild size="sm" variant="outline">
              <Link href="/credits">View credit history</Link>
            </Button>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3 py-20 text-center">
            <GenerationStatusBadge
              status={generation.status}
              errorCode={generation.error_code}
            />
            {isInFlight(generation.status) && (
              <p className="text-muted-foreground text-xs">
                {generation.error_code === "PROVIDER_OUTCOME_UNKNOWN"
                  ? "Vivid is checking whether the provider accepted this request. Your credits remain on hold; it will not be retried automatically."
                  : "This updates automatically — no need to refresh."}
              </p>
            )}
          </div>
        )}
      </div>

      <GenerationCreditSummary generation={generation} />

      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-3">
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
          <Field label="Output resolution" value={generation.resolution} mono />
        )}
        {generation.aspect_ratio && (
          <Field label="Aspect ratio" value={generation.aspect_ratio} mono />
        )}
        <Field
          label="Created"
          value={
            generation.created_at
              ? format(
                  new Date(generation.created_at),
                  "MMM d, yyyy \u00b7 h:mm a",
                )
              : "\u2014"
          }
        />
      </dl>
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
