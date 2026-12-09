"use client";

import { useState } from "react";
import { getStorageUsage, type StorageUsage } from "~/actions/storage";
import { Button } from "~/components/ui/button";
import { formatBytes } from "~/lib/storage-display";

export function StorageUsagePanel({
  initialUsage,
}: {
  initialUsage: StorageUsage | null;
}) {
  const [usage, setUsage] = useState(initialUsage);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(!initialUsage);

  async function retry() {
    setLoading(true);
    setError(false);
    try {
      setUsage(await getStorageUsage());
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }

  if (!usage) {
    return (
      <section
        className="border-border bg-card rounded-lg border p-6"
        aria-live="polite"
      >
        <h2 className="font-medium">Storage usage isn’t available</h2>
        <p className="text-muted-foreground mt-2 text-sm">
          We couldn’t load your storage details. Your files have not been
          changed.
        </p>
        {error ? (
          <p role="alert" className="text-destructive mt-3 text-sm">
            Try again in a moment.
          </p>
        ) : null}
        <Button
          type="button"
          className="mt-4"
          onClick={() => void retry()}
          disabled={loading}
        >
          {loading ? "Loading…" : "Try again"}
        </Button>
      </section>
    );
  }

  const categories = Object.entries(usage.categories).sort((a, b) =>
    a[0].localeCompare(b[0]),
  );

  return (
    <div className="space-y-5">
      <section
        className="grid gap-3 sm:grid-cols-3"
        aria-label="Storage totals"
      >
        <Metric
          label="Verified stored data"
          value={formatBytes(usage.persistent_bytes)}
          detail={`${usage.known_file_count} files with verified sizes`}
        />
        <Metric
          label="File sizes to check"
          value={usage.unverified_file_count.toLocaleString()}
          detail="Older files with no verified size"
        />
        <Metric
          label="Temporary uploads"
          value={formatBytes(usage.temporary_uploads.reserved_bytes)}
          detail={`${usage.temporary_uploads.count.toLocaleString()} active reservations`}
        />
      </section>

      <section className="border-border bg-card rounded-lg border p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="font-medium">By file type</h2>
            <p className="text-muted-foreground mt-1 text-sm">
              Temporary uploads are shown separately from files already saved.
            </p>
          </div>
          {!usage.account_quota_configured ? (
            <span className="text-muted-foreground rounded-full border px-2.5 py-1 text-xs">
              No storage limit configured
            </span>
          ) : null}
        </div>

        {categories.length ? (
          <ul className="divide-border mt-5 divide-y">
            {categories.map(([category, totals]) => (
              <li
                key={category}
                className="flex flex-wrap items-center justify-between gap-2 py-3 first:pt-0 last:pb-0"
              >
                <div>
                  <p className="text-sm font-medium">
                    {category.replaceAll("_", " ")}
                  </p>
                  <p className="text-muted-foreground mt-0.5 text-xs">
                    {totals.file_count.toLocaleString()} files
                    {totals.unverified_file_count
                      ? ` · ${totals.unverified_file_count.toLocaleString()} sizes unverified`
                      : ""}
                  </p>
                </div>
                <span className="font-data text-sm tabular-nums">
                  {formatBytes(totals.bytes)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <div className="mt-5 rounded-md border border-dashed px-4 py-8 text-center">
            <p className="text-sm font-medium">No saved files yet</p>
            <p className="text-muted-foreground mt-1 text-sm">
              Files you upload or create will be counted here.
            </p>
          </div>
        )}
      </section>

      <p className="text-muted-foreground text-xs leading-relaxed">
        This page reports storage usage only. Vivid has not configured an
        account storage limit, so these numbers do not indicate that uploads are
        blocked at a quota.
      </p>
    </div>
  );
}

function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <section className="border-border bg-card rounded-lg border p-4">
      <p className="text-muted-foreground text-xs">{label}</p>
      <p className="font-display mt-2 text-2xl font-semibold tabular-nums">
        {value}
      </p>
      <p className="text-muted-foreground mt-1 text-xs">{detail}</p>
    </section>
  );
}
