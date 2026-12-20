"use client";

import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Film,
  Loader2,
  MonitorPlay,
} from "lucide-react";
import type { EditorProject, EditorRenderJob } from "~/actions/projects";
import { cn } from "~/lib/utils";
import type { StaleReason } from "./timeline-model";
import { isRenderJobActive } from "./timeline-model";

const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  preparing: "Preparing",
  rendering: "Rendering",
  uploading: "Uploading",
  completed: "Completed",
  failed: "Failed",
};

const STALE_LABEL: Record<StaleReason, string> = {
  never_rendered: "This project has no final render yet.",
  timeline_edited: "Edits since last render.",
  shot_regenerated: "A scene was regenerated since the last render.",
};

const BLOCK_REASON_LABEL: Record<string, string> = {
  unfinished_tasks: "Wait for generation and production tasks to finish.",
  render_running: "A render is already running for this production.",
  no_clips: "Add at least one clip to the timeline.",
  locked_clips: "Some clips do not have a completed shot yet.",
  no_production: "Generate this project before rendering edits.",
  asset_entitlement_required:
    "A premium asset in the timeline is not available on this plan.",
  asset_unavailable: "An asset in the timeline is no longer available.",
};

export function describeBlockReason(reason: string | null) {
  if (!reason) return null;
  return BLOCK_REASON_LABEL[reason] ?? reason.replaceAll("_", " ");
}

function formatClock(seconds: number | null | undefined) {
  if (seconds == null || !Number.isFinite(seconds)) return null;
  const safe = Math.max(0, seconds);
  return `${Math.floor(safe / 60)}:${Math.floor(safe % 60)
    .toString()
    .padStart(2, "0")}`;
}

/**
 * Real render pipeline stages (`EditorRenderJob.status`). The stepper in the
 * render_monitoring frames is driven by these server states only; a stage is
 * never advanced optimistically.
 */
const RENDER_STAGES = [
  { status: "queued", label: "Queued" },
  { status: "preparing", label: "Preparing" },
  { status: "rendering", label: "Rendering" },
  { status: "uploading", label: "Uploading" },
  { status: "completed", label: "Published" },
] as const;

export function renderPipelineStage(
  status: string,
): { index: number; failed: boolean } {
  if (status === "failed") return { index: -1, failed: true };
  const index = RENDER_STAGES.findIndex((stage) => stage.status === status);
  return { index: index === -1 ? 0 : index, failed: false };
}

function RenderPipeline({ job }: { job: EditorRenderJob }) {
  const { index, failed } = renderPipelineStage(job.status);
  return (
    <ol className="studio-pipeline" aria-label="Render pipeline">
      {RENDER_STAGES.map((stage, position) => {
        const state = failed
          ? position === 0
            ? "is-failed"
            : "is-queued"
          : position < index
            ? "is-done"
            : position === index
              ? "is-active"
              : "is-queued";
        return (
          <li key={stage.status} className={`studio-pipeline-step ${state}`}>
            <span className="studio-pipeline-dot" aria-hidden="true" />
            <span className="studio-pipeline-label">{stage.label}</span>
            <span className="sr-only">
              {state === "is-done"
                ? " (done)"
                : state === "is-active"
                  ? " (in progress)"
                  : state === "is-failed"
                    ? " (failed)"
                    : " (queued)"}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function JobProgress({ job }: { job: EditorRenderJob }) {
  const active = isRenderJobActive(job.status);
  const progress =
    typeof job.progress === "number"
      ? Math.max(0, Math.min(100, job.progress))
      : null;
  return (
    <div className="studio-render-hero" data-testid="render-progress">
      <div className="studio-render-hero-head">
        <span className="studio-render-percent">
          {progress != null ? `${progress}%` : "—"}
        </span>
        <span className="studio-render-stage">
          {STATUS_LABEL[job.status] ?? job.status}
          {job.step ? ` · ${job.step}` : ""}
        </span>
      </div>
      <div
        className="studio-render-bar"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={progress ?? undefined}
        aria-valuetext={
          progress != null
            ? `${progress}% complete`
            : "Percentage not reported by the renderer"
        }
        aria-label={`Render progress: ${STATUS_LABEL[job.status] ?? job.status}`}
      >
        <div
          className={cn(
            "studio-render-bar-fill",
            progress == null && active && "is-indeterminate",
          )}
          style={progress != null ? { width: `${progress}%` } : undefined}
        />
      </div>
      <RenderPipeline job={job} />
    </div>
  );
}

export interface RenderPanelProps {
  project: EditorProject;
  durationSeconds: number;
  revision: number;
  renderedRevision: number | null;
  staleReasons: StaleReason[];
  masterRender: EditorRenderJob | null;
  masterBusy: boolean;
  masterWaiting: boolean;
  masterError: string | null;
  onRenderMaster: () => void;
  renderDisabledReason: string | null;
  previewJob: EditorRenderJob | null;
  previewStale: boolean;
  previewBusy: boolean;
  previewError: string | null;
  previewNotice: string | null;
  previewMaxSeconds: number;
  onRenderPreview: () => void;
}

export function RenderPanel({
  project,
  durationSeconds,
  revision,
  renderedRevision,
  staleReasons,
  masterRender,
  masterBusy,
  masterWaiting,
  masterError,
  onRenderMaster,
  renderDisabledReason,
  previewJob,
  previewStale,
  previewBusy,
  previewError,
  previewNotice,
  previewMaxSeconds,
  onRenderPreview,
}: RenderPanelProps) {
  const masterActive = isRenderJobActive(masterRender?.status);
  const previewActive = isRenderJobActive(previewJob?.status);
  const masterCompleted = masterRender?.status === "completed";
  const masterFailed = masterRender?.status === "failed";
  const current = masterCompleted && staleReasons.length === 0;

  return (
    <section
      className="bg-card rounded-xl border"
      aria-label="Render and export"
    >
      <div className="border-b px-3 py-2">
        <h2 className="flex items-center gap-2 text-sm font-medium">
          <Film className="text-muted-foreground size-4" aria-hidden />
          Render &amp; export
        </h2>
      </div>

      <div className="space-y-5 p-3">
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <div>
              <p className="text-sm font-medium">Preview · 420p</p>
              <p className="text-muted-foreground text-[11px]">
                Approximate, up to {Math.round(previewMaxSeconds / 60)} min. No
                credits and never replaces the final video.
              </p>
            </div>
          </div>

          {previewJob && previewActive && <JobProgress job={previewJob} />}
          {previewJob?.status === "completed" && (
            <div
              className="space-y-1 text-[11px]"
              data-testid="preview-complete"
            >
              <p className="text-success flex items-center gap-1">
                <CheckCircle2 className="size-3" />
                Preview ready
                {previewJob.duration_seconds != null
                  ? ` · ${formatClock(previewJob.duration_seconds)}`
                  : ""}
                {previewJob.truncated
                  ? ` · capped at ${formatClock(previewMaxSeconds)}`
                  : ""}
              </p>
              {previewJob.output_url && (
                <a
                  className="text-primary inline-flex items-center gap-1 underline-offset-2 hover:underline"
                  href={previewJob.output_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  <Download className="size-3" />
                  Download preview
                </a>
              )}
              {previewJob.truncated && (
                <p className="text-amber-600 dark:text-amber-400">
                  Preview covers only the first {formatClock(previewMaxSeconds)}{" "}
                  of this timeline.
                </p>
              )}
              <p className="text-muted-foreground inline-flex items-center gap-1">
                <MonitorPlay className="size-3" />
                Watch it in the preview player above.
              </p>
              {previewStale && (
                <p className="text-amber-600 dark:text-amber-400">
                  This preview was rendered before your latest edit.
                </p>
              )}
            </div>
          )}
          {previewJob?.status === "failed" && (
            <div className="space-y-1" data-testid="preview-failed">
              <p className="text-destructive flex items-start gap-1 text-xs">
                <AlertTriangle className="mt-0.5 size-3 shrink-0" />
                <span>
                  The preview could not be created. Your project and final video
                  were not changed.
                </span>
              </p>
              <p className="text-muted-foreground text-[11px]">
                Your final video and project status were not changed.
              </p>
            </div>
          )}
          {previewError && (
            <p className="text-destructive text-xs" role="alert">
              {previewError}
            </p>
          )}
          {previewNotice && !previewError && (
            <p className="text-muted-foreground text-[11px]">{previewNotice}</p>
          )}
          {!previewJob && !previewError && (
            <p className="text-muted-foreground text-[11px]">
              No preview rendered in this session.
            </p>
          )}

          <button
            type="button"
            className="border-border bg-background hover:bg-muted inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-sm font-medium disabled:pointer-events-none disabled:opacity-50"
            onClick={onRenderPreview}
            disabled={
              previewBusy || previewActive || Boolean(renderDisabledReason)
            }
          >
            {previewBusy || previewActive ? (
              <Loader2 className="size-3 animate-spin" />
            ) : (
              <MonitorPlay className="size-3" />
            )}
            {previewBusy
              ? "Queueing…"
              : previewActive
                ? "Preview rendering…"
                : "Preview render (420p)"}
          </button>
          {renderDisabledReason && (
            <p className="text-muted-foreground text-[11px]">
              {renderDisabledReason}
            </p>
          )}
        </div>

        <div className="space-y-2 border-t pt-4">
          <div className="flex items-center justify-between gap-2">
            <div>
              <p className="text-sm font-medium">Final video</p>
              <p className="text-muted-foreground text-[11px]">
                {project.resolution} · {formatClock(durationSeconds) ?? "0:00"}{" "}
                of clips
              </p>
            </div>
            {current && (
              <span
                className="text-success inline-flex items-center gap-1 text-[11px]"
                data-testid="render-current"
              >
                <CheckCircle2 className="size-3" />
                Up to date
              </span>
            )}
          </div>

          {staleReasons.length > 0 && (
            <ul
              className="list-disc space-y-0.5 pl-4 text-[11px] text-amber-600 dark:text-amber-400"
              data-testid="render-staleness"
            >
              {staleReasons.map((reason) => (
                <li key={reason}>{STALE_LABEL[reason]}</li>
              ))}
            </ul>
          )}

          {masterActive && masterRender && (
            <div className="space-y-1">
              <JobProgress job={masterRender} />
              <p className="text-muted-foreground text-[11px]">
                The previous video stays playable until this render finishes.
              </p>
            </div>
          )}
          {masterWaiting && !masterActive && (
            <p className="text-muted-foreground text-[11px]" role="status">
              Queued — waiting for the renderer to start.
            </p>
          )}

          {masterError && (
            <div className="space-y-1" role="alert">
              <p className="text-destructive text-xs">{masterError}</p>
              {project.output_url && (
                <p className="text-muted-foreground text-[11px]">
                  Your previous video is still available below.
                </p>
              )}
            </div>
          )}

          {masterFailed && (
            <div className="space-y-1" data-testid="master-failed">
              <p className="text-destructive flex items-start gap-1 text-xs">
                <AlertTriangle className="mt-0.5 size-3 shrink-0" />
                <span>The last render could not be completed.</span>
              </p>
              <p className="text-muted-foreground text-[11px]">
                {project.output_url
                  ? "The previous video was preserved and is still playable and downloadable."
                  : "No video was produced; fix the timeline or clip errors and try again."}
              </p>
            </div>
          )}

          {project.status === "failed" && project.error_message && (
            <p className="text-destructive text-xs" role="alert">
              The production could not be completed. Your existing clips and
              previous successful render are still available.
            </p>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="bg-primary text-primary-foreground hover:bg-primary/80 inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-sm font-medium disabled:pointer-events-none disabled:opacity-50"
              onClick={onRenderMaster}
              disabled={true}
            >
              {masterBusy || masterActive ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <Film className="size-3" />
              )}
              Full-quality export unavailable
            </button>
            <span
              className="text-muted-foreground text-[11px]"
              data-testid="export-pricing-unavailable"
            >
              A price for these settings must be shown and approved before
              rendering. You can still create the free capped preview.
            </span>
            {renderDisabledReason && (
              <span className="text-muted-foreground text-[11px]">
                {renderDisabledReason}
              </span>
            )}
          </div>

          <div className="space-y-1 border-t pt-3">
            <p className="text-xs font-medium">Downloads</p>
            {current && masterRender?.output_url ? (
              <a
                className="text-primary inline-flex items-center gap-1 text-xs underline-offset-2 hover:underline"
                href={masterRender.output_url}
                target="_blank"
                rel="noreferrer"
                data-testid="editor-download"
              >
                <Download className="size-3" />
                Download edited video
              </a>
            ) : (
              <p
                className="text-muted-foreground text-[11px]"
                data-testid="export-disabled"
              >
                {masterCompleted
                  ? "Render the latest edits to export an up-to-date video."
                  : "Render the video to enable the edited-video download."}
              </p>
            )}
            {masterCompleted &&
              staleReasons.length > 0 &&
              masterRender?.output_url && (
                <a
                  className="text-muted-foreground inline-flex items-center gap-1 text-[11px] underline-offset-2 hover:underline"
                  href={masterRender.output_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  <Download className="size-3" />
                  Download last rendered video (out of date)
                </a>
              )}
            {project.output_url && (
              <a
                className="text-primary inline-flex items-center gap-1 text-xs underline-offset-2 hover:underline"
                href={project.output_url}
                target="_blank"
                rel="noreferrer"
                data-testid="project-video-download"
              >
                <Download className="size-3" />
                Project video (last successful render)
              </a>
            )}
            {renderedRevision != null && (
              <p className="text-muted-foreground text-[11px]">
                Rendered revision {renderedRevision} · current revision{" "}
                {revision}
              </p>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
