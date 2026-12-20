"use client";

import { Download, Loader2, RotateCcw, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import {
  deleteStoredFilePermanently,
  getStoredFileDownloadUrl,
  listStoredFiles,
  restoreStoredFile,
  trashStoredFile,
  type StoredFile,
} from "~/actions/storage";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { formatBytes } from "~/lib/storage-display";
import {
  canDeletePermanently,
  canRestore,
  describeRetention,
  describeStoredFileStatus,
} from "~/lib/stored-file-lifecycle";

const PAGE_SIZE = 50;
const CATEGORIES = [
  ["all", "All files"],
  ["upload", "Uploads"],
  ["generated", "Generated"],
  ["derivative", "Derivatives"],
  ["render", "Renders"],
  ["preview", "Previews"],
  ["branding", "Branding"],
] as const;

export function StoredFilesPanel({
  initialFiles,
  initialTotal,
  initialHasMore,
  initialNextCursor,
}: {
  initialFiles: StoredFile[] | null;
  initialTotal: number;
  initialHasMore: boolean;
  initialNextCursor: string | null;
}) {
  const [files, setFiles] = useState(initialFiles);
  const [total, setTotal] = useState(initialTotal);
  const [hasMore, setHasMore] = useState(initialHasMore);
  const [nextCursor, setNextCursor] = useState(initialNextCursor);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [appliedCategory, setAppliedCategory] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(
    initialFiles ? "" : "Files could not be loaded.",
  );
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState("");
  const [view, setView] = useState<"active" | "trash">("active");
  const [mutatingId, setMutatingId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  async function reload(nextView: "active" | "trash" = view) {
    const result = await listStoredFiles({
      limit: PAGE_SIZE,
      query: appliedQuery,
      category: appliedCategory,
      view: nextView,
    });
    setFiles(result.files);
    setTotal(result.total);
    setHasMore(result.has_more);
    setNextCursor(result.next_cursor);
  }

  async function runFileAction(
    file: StoredFile,
    action: "trash" | "restore" | "delete",
  ) {
    setMutatingId(file.id);
    setError("");
    try {
      if (action === "trash") await trashStoredFile(file.id);
      else if (action === "restore") await restoreStoredFile(file.id);
      else await deleteStoredFilePermanently(file.id);
      setConfirmDeleteId(null);
      await reload();
    } catch {
      setError(
        action === "delete"
          ? "That file could not be deleted. It is still in your library."
          : "That change did not apply. Refresh the list and try again.",
      );
    } finally {
      setMutatingId(null);
    }
  }

  async function downloadFile(file: StoredFile) {
    setDownloadingId(file.id);
    setDownloadError("");
    try {
      const url = await getStoredFileDownloadUrl(file.id);
      window.location.assign(url);
    } catch {
      setDownloadError(
        "That file is unavailable now. Refresh the list and try again.",
      );
    } finally {
      setDownloadingId(null);
    }
  }

  async function search(event?: React.FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    setBusy(true);
    setError("");
    const nextQuery = query.trim();
    const nextCategory = category === "all" ? "" : category;
    try {
      const result = await listStoredFiles({
        limit: PAGE_SIZE,
        query: nextQuery,
        category: nextCategory,
        view,
      });
      setFiles(result.files);
      setTotal(result.total);
      setHasMore(result.has_more);
      setNextCursor(result.next_cursor);
      setAppliedQuery(nextQuery);
      setAppliedCategory(nextCategory);
    } catch {
      setError(
        "Saved files could not be loaded. Your files have not been changed.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function loadMore() {
    if (!files || !nextCursor) return;
    setBusy(true);
    setError("");
    try {
      const result = await listStoredFiles({
        limit: PAGE_SIZE,
        cursor: nextCursor,
        query: appliedQuery,
        category: appliedCategory,
        view,
      });
      setFiles((current) => [...(current ?? []), ...result.files]);
      setHasMore(result.has_more);
      setNextCursor(result.next_cursor);
      setTotal(result.total);
    } catch {
      setError("More saved files could not be loaded. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-4" aria-labelledby="stored-files-heading">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="stored-files-heading" className="text-xl font-semibold">
            Saved files
          </h2>
          <p className="text-muted-foreground mt-1 text-sm">
            Browse files recorded in Vivid’s storage inventory. Items with an
            unknown size remain labelled as unverified.
          </p>
        </div>
        <p className="text-muted-foreground text-xs">
          {total.toLocaleString()} recorded
        </p>
      </header>

      <div
        className="flex flex-wrap gap-2"
        role="tablist"
        aria-label="Saved file view"
      >
        {(
          [
            ["active", "Active files"],
            ["trash", "Trash"],
          ] as const
        ).map(([value, label]) => (
          <Button
            key={value}
            role="tab"
            aria-selected={view === value}
            variant={view === value ? "default" : "outline"}
            onClick={() => {
              setView(value);
              setConfirmDeleteId(null);
              setBusy(true);
              setError("");
              void reload(value).finally(() => setBusy(false));
            }}
          >
            {label}
          </Button>
        ))}
      </div>

      <form
        onSubmit={(event) => void search(event)}
        className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_12rem_auto]"
      >
        <div className="relative">
          <Search
            aria-hidden="true"
            className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2"
          />
          <Input
            aria-label="Search saved files"
            className="pl-9"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            maxLength={200}
            placeholder="Search file category or type…"
          />
        </div>
        <select
          aria-label="Filter saved files by category"
          className="border-border bg-background h-10 rounded-md border px-3 text-sm"
          value={category}
          onChange={(event) => setCategory(event.target.value)}
        >
          {CATEGORIES.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <Button type="submit" disabled={busy}>
          {busy ? "Loading…" : "Apply"}
        </Button>
      </form>

      {error ? (
        <div className="border-border rounded-md border p-4" role="alert">
          <p className="text-destructive text-sm">{error}</p>
          <Button
            className="mt-3"
            variant="outline"
            onClick={() => void search()}
            disabled={busy}
          >
            Try again
          </Button>
        </div>
      ) : null}
      {downloadError ? (
        <p role="alert" className="text-destructive text-sm">
          {downloadError}
        </p>
      ) : null}
      {files?.length === 0 ? (
        <div className="rounded-lg border border-dashed p-8 text-center">
          <h3 className="font-medium">No matching files</h3>
          <p className="text-muted-foreground mt-1 text-sm">
            Files appear here after Vivid registers them in your account’s
            storage inventory.
          </p>
        </div>
      ) : null}
      {files?.length ? (
        <ul className="divide-border divide-y overflow-hidden rounded-lg border">
          {files.map((file) => (
            <FileRow
              key={file.id}
              file={file}
              view={view}
              downloading={downloadingId === file.id}
              busy={mutatingId === file.id}
              confirmingDelete={confirmDeleteId === file.id}
              onDownload={() => void downloadFile(file)}
              onTrash={() => void runFileAction(file, "trash")}
              onRestore={() => void runFileAction(file, "restore")}
              onAskDelete={() => setConfirmDeleteId(file.id)}
              onCancelDelete={() => setConfirmDeleteId(null)}
              onDelete={() => void runFileAction(file, "delete")}
            />
          ))}
        </ul>
      ) : null}
      {busy && !files?.length ? (
        <p className="text-muted-foreground flex items-center justify-center gap-2 py-8 text-sm">
          <Loader2
            className="size-4 animate-spin motion-reduce:animate-none"
            aria-hidden="true"
          />
          Loading files…
        </p>
      ) : null}
      {hasMore ? (
        <div className="text-center">
          <Button
            variant="outline"
            onClick={() => void loadMore()}
            disabled={busy}
          >
            {busy ? "Loading…" : "Load more files"}
          </Button>
        </div>
      ) : null}
      <p className="text-muted-foreground text-xs">
        Moving a file to trash starts a 30-day recovery window. Permanent
        deletion becomes available only after that window closes, and a file
        still referenced by a project, generation or render is never removed.
      </p>
    </section>
  );
}

function FileRow({
  file,
  view,
  downloading,
  busy,
  confirmingDelete,
  onDownload,
  onTrash,
  onRestore,
  onAskDelete,
  onCancelDelete,
  onDelete,
}: {
  file: StoredFile;
  view: "active" | "trash";
  downloading: boolean;
  busy: boolean;
  confirmingDelete: boolean;
  onDownload: () => void;
  onTrash: () => void;
  onRestore: () => void;
  onAskDelete: () => void;
  onCancelDelete: () => void;
  onDelete: () => void;
}) {
  const trashed = view === "trash";
  const retentionLabel = describeRetention(file);
  const restorable = canRestore(file);
  const deletable = canDeletePermanently(file);
  return (
    <li className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0">
        <h3 className="truncate text-sm font-medium">{file.file_name}</h3>
        <p className="text-muted-foreground mt-1 text-xs">
          {file.category.replaceAll("_", " ")} ·{" "}
          {file.content_type ?? file.source_record_type.replaceAll("_", " ")} ·{" "}
          {describeStoredFileStatus(file.status)}
        </p>
        <p className="text-muted-foreground mt-1 text-xs">
          {file.size_verified && file.size_bytes !== null
            ? formatBytes(file.size_bytes)
            : "Size not verified"}
          {file.project_id
            ? ` · Project ${file.project_id}`
            : " · Account file"}
          {trashed && retentionLabel
            ? ` · ${retentionLabel}`
            : file.created_at
              ? ` · ${new Date(file.created_at).toLocaleDateString()}`
              : ""}
        </p>
      </div>
      <div className="flex shrink-0 flex-wrap gap-2">
        {trashed ? (
          <>
            <Button
              type="button"
              variant="outline"
              onClick={onRestore}
              disabled={busy || !restorable}
              aria-label={`Restore ${file.file_name}`}
            >
              <RotateCcw aria-hidden="true" className="size-4" /> Restore
            </Button>
            {confirmingDelete ? (
              <>
                <Button
                  type="button"
                  variant="destructive"
                  onClick={onDelete}
                  disabled={busy}
                >
                  {busy ? "Deleting…" : "Confirm delete"}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  onClick={onCancelDelete}
                  disabled={busy}
                >
                  Cancel
                </Button>
              </>
            ) : (
              <Button
                type="button"
                variant="outline"
                onClick={onAskDelete}
                disabled={busy || !deletable}
                aria-label={`Delete ${file.file_name} permanently`}
                title={
                  deletable
                    ? undefined
                    : "Permanent deletion opens after the 30-day recovery window"
                }
              >
                <Trash2 aria-hidden="true" className="size-4" /> Delete
              </Button>
            )}
          </>
        ) : file.status === "available" ? (
          <>
            <Button
              type="button"
              variant="outline"
              onClick={onDownload}
              disabled={downloading || busy}
              aria-label={`Download ${file.file_name}`}
            >
              <Download aria-hidden="true" className="size-4" />{" "}
              {downloading ? "Preparing…" : "Download"}
            </Button>
            <Button
              type="button"
              variant="ghost"
              onClick={onTrash}
              disabled={busy}
              aria-label={`Move ${file.file_name} to trash`}
            >
              <Trash2 aria-hidden="true" className="size-4" /> Trash
            </Button>
          </>
        ) : (
          <span className="text-muted-foreground shrink-0 text-xs">
            Download unavailable until verified
          </span>
        )}
      </div>
    </li>
  );
}
