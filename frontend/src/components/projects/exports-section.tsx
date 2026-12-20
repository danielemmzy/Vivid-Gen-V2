"use client";

import { useEffect, useState } from "react";
import { Download, RefreshCw, Share2 } from "lucide-react";
import { listExports, type ExportResult } from "~/actions/exports";
import { Button } from "~/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "~/components/ui/dialog";
import { cn } from "~/lib/utils";

/**
 * Lists existing, downloadable export records. New export creation remains
 * unavailable because the backend's create path requires a quote and approval
 * contract that is not implemented yet.
 */
export function ExportsSection({ projectId }: { projectId: string }) {
  const [exports, setExports] = useState<ExportResult[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    listExports(projectId)
      .then(({ exports: next }) => {
        if (!cancelled) setExports(next);
      })
      .catch(() => {
        if (!cancelled) setLoadError(true);
      })
      .finally(() => {
        if (!cancelled) {
          setLoaded(true);
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  async function refreshExports() {
    setLoading(true);
    setLoadError(false);
    try {
      const result = await listExports(projectId);
      setExports(result.exports);
      setLoaded(true);
    } catch {
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium">Exports</h2>
        <div className="flex items-center gap-2">
          <ExportMasterCutDialog
            exports={exports}
            loading={loading}
            onRefresh={refreshExports}
          />
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => void refreshExports()}
            disabled={loading}
          >
            <RefreshCw
              className={cn(
                "size-4",
                loading && "animate-spin motion-reduce:animate-none",
              )}
            />
            Refresh
          </Button>
        </div>
      </div>

      <p className="text-muted-foreground rounded-lg border border-dashed p-3 text-sm">
        New full-quality exports are unavailable until Vivid can show a price
        for the selected settings and get your approval. Existing exports remain
        available below.
      </p>

      {loadError ? (
        <p role="alert" className="text-destructive text-sm">
          Couldn’t load existing exports. Select Refresh to try again.
        </p>
      ) : null}

      {loaded && exports.length === 0 ? (
        <p className="text-muted-foreground rounded-lg border px-3 py-4 text-sm">
          No saved exports for this project yet.
        </p>
      ) : null}

      {loaded && exports.length > 0 && (
        <div className="space-y-2">
          {exports.map((exp) => (
            <div
              key={exp.id}
              className="flex items-center justify-between gap-3 rounded-lg border p-3 text-sm"
            >
              <div className="min-w-0">
                <p className="truncate">
                  {exp.platform} &middot; {exp.aspect_ratio}
                </p>
                {exp.status === "failed" && (
                  <p className="text-destructive text-xs">{exp.error}</p>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <span
                  className={cn(
                    "text-xs",
                    exp.status === "completed" && "text-success",
                    exp.status === "failed" && "text-destructive",
                    exp.status === "processing" && "text-warning",
                  )}
                >
                  {exp.status}
                </span>
                {exp.status === "completed" && exp.download_url && (
                  <a
                    href={exp.download_url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-xs underline underline-offset-2"
                  >
                    Download
                  </a>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

/**
 * Approved `project_storyboard_master_cut_export_modal_state` composition.
 *
 * The frame's platform/format picker is rendered from the export contract's own
 * aspect-ratio vocabulary, but creation stays fail-closed: the primary action is
 * disabled and states that a price and approval are required (PD-72/73). No
 * price, resolution tier or delivery estimate is fabricated.
 */
function ExportMasterCutDialog({
  exports,
  loading,
  onRefresh,
}: {
  exports: ExportResult[];
  loading: boolean;
  onRefresh: () => Promise<void>;
}) {
  const ratios = Array.from(
    new Set(exports.map((item) => item.aspect_ratio).filter(Boolean)),
  );
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button type="button" size="sm" variant="outline">
          <Share2 className="size-4" aria-hidden="true" />
          Export
        </Button>
      </DialogTrigger>
      <DialogContent className="studio-export-sheet">
        <DialogHeader className="space-y-1 text-left">
          <span className="studio-kicker">
            Master cut <span aria-hidden="true">/</span> Export
          </span>
          <DialogTitle className="text-base">Export master cut</DialogTitle>
          <DialogDescription className="studio-field-hint">
            Exports are produced from the last successful render. The price for
            the selected settings must be shown and approved before a new export
            can start.
          </DialogDescription>
        </DialogHeader>

        <div className="studio-export-options">
          <div className="studio-export-option is-gated">
            <span className="studio-export-option-title">Master cut</span>
            <span className="studio-export-option-meta">
              Full-quality video from the last render
            </span>
            <span className="studio-export-badge">Price required</span>
          </div>
          <div className="studio-export-option is-gated">
            <span className="studio-export-option-title">Aspect variants</span>
            <span className="studio-export-option-meta">
              {ratios.length > 0
                ? `Previously exported: ${ratios.join(", ")}`
                : "No exported aspect ratio yet"}
            </span>
            <span className="studio-export-badge">Not configured</span>
          </div>
        </div>

        <div className="studio-export-list">
          <p className="studio-field-label">Existing exports</p>
          {loading ? (
            <p className="studio-field-hint" role="status">
              Loading exports…
            </p>
          ) : exports.length === 0 ? (
            <p className="studio-field-hint">
              No saved exports for this project yet.
            </p>
          ) : (
            <ul className="studio-export-items">
              {exports.map((exp) => (
                <li key={exp.id} className="studio-export-item">
                  <span className="studio-export-item-title">
                    {exp.platform} · {exp.aspect_ratio}
                  </span>
                  <span className={`studio-export-item-status is-${exp.status}`}>
                    {exp.status}
                  </span>
                  {exp.status === "completed" && exp.download_url ? (
                    <a
                      className="studio-text-link"
                      href={exp.download_url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <Download className="size-3.5" aria-hidden="true" />
                      Download
                    </a>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="studio-export-footer">
          <Button type="button" variant="ghost" onClick={() => void onRefresh()}>
            Refresh list
          </Button>
          <Button type="button" disabled>
            Export unavailable — price and approval required
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
