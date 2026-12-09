"use client";

import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { listExports, type ExportResult } from "~/actions/exports";
import { Button } from "~/components/ui/button";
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
