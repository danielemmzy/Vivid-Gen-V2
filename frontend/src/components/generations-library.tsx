"use client";

import { formatDistanceToNow } from "date-fns/formatDistanceToNow";
import { Loader2, Play, Search } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { listGenerations, type GenerationResult } from "~/actions/generation";
import { GenerationStatusBadge } from "~/components/generation-status-badge";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "~/components/ui/select";
import {
  GENERATION_TYPES,
  isVideoType,
  TYPE_LABELS,
} from "~/lib/generation-types";
import { generationLibraryViewState } from "~/components/generation-library-model";

type StatusFilter = "all" | "processing" | "completed" | "failed";

const PAGE_SIZE = 50;

export function GenerationsLibrary({
  generations,
  initialHasMore = false,
  initialNextCursor = null,
  isVerified = true,
  initialError = null,
}: {
  generations: GenerationResult[];
  initialHasMore?: boolean;
  initialNextCursor?: string | null;
  isVerified?: boolean;
  initialError?: string | null;
}) {
  const [items, setItems] = useState(generations);
  const [hasMore, setHasMore] = useState(initialHasMore);
  const [nextCursor, setNextCursor] = useState(initialNextCursor);
  const [loadingMore, setLoadingMore] = useState(false);
  const [filtering, setFiltering] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(initialError);
  const [query, setQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [appliedFilters, setAppliedFilters] = useState<{
    query?: string;
    type?: string;
    status: StatusFilter;
  }>({ status: "all" });
  const actionLock = useRef(false);
  const emptyState = generationLibraryViewState({
    hasItems: items.length > 0,
    hasFilters: Boolean(
      appliedFilters.query ||
      appliedFilters.type ||
      appliedFilters.status !== "all",
    ),
    hasError: Boolean(loadError),
  });

  if (!isVerified) {
    return (
      <p
        role="status"
        className="text-muted-foreground rounded-xl border p-5 text-sm"
      >
        Verify your email to see your generations. Your saved work will appear
        here afterward.
      </p>
    );
  }

  const knownTypes = [...GENERATION_TYPES, "movie_shot", "text_to_speech"];
  const types = Array.from(
    new Set([...knownTypes, ...items.map((g) => g.type)]),
  );

  async function retryInitialLoad() {
    if (actionLock.current) return;
    actionLock.current = true;
    setFiltering(true);
    setLoadError(null);
    try {
      const page = await listGenerations(PAGE_SIZE, undefined, appliedFilters);
      setItems(page.generations);
      setHasMore(page.has_more);
      setNextCursor(page.next_cursor);
      setAppliedFilters({ status: "all" });
    } catch {
      setLoadError(
        "We couldn’t load your generations. Check your connection and try again.",
      );
    } finally {
      actionLock.current = false;
      setFiltering(false);
    }
  }

  async function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (actionLock.current) return;
    actionLock.current = true;
    setFiltering(true);
    setLoadError(null);
    const nextFilters = {
      query: query.trim() || undefined,
      type: typeFilter === "all" ? undefined : typeFilter,
      status: statusFilter,
    };
    try {
      const page = await listGenerations(PAGE_SIZE, undefined, nextFilters);
      setItems(page.generations);
      setHasMore(page.has_more);
      setNextCursor(page.next_cursor);
      setAppliedFilters(nextFilters);
    } catch {
      setLoadError(
        "We couldn’t apply those filters. Check your connection and try again.",
      );
    } finally {
      actionLock.current = false;
      setFiltering(false);
    }
  }

  async function loadMore() {
    if (actionLock.current) return;
    actionLock.current = true;
    setLoadingMore(true);
    setLoadError(null);
    try {
      // Cursor pages keep their position when newer generations arrive. The
      // library is a live view, so each page reevaluates current filters.
      if (!nextCursor) return;
      const next = await listGenerations(PAGE_SIZE, nextCursor, appliedFilters);
      setItems((current) => {
        const seen = new Set(current.map((g) => g.id));
        return [...current, ...next.generations.filter((g) => !seen.has(g.id))];
      });
      setHasMore(next.has_more);
      setNextCursor(next.next_cursor);
    } catch {
      setLoadError(
        "We couldn’t load more generations. Check your connection and try again.",
      );
    } finally {
      actionLock.current = false;
      setLoadingMore(false);
    }
  }

  return (
    <div className="space-y-4">
      <form
        onSubmit={(event) => void applyFilters(event)}
        className="flex flex-col gap-2 sm:flex-row sm:items-center"
      >
        <div className="relative flex-1">
          <Search
            aria-hidden="true"
            className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2"
          />
          <Input
            aria-label="Search generations"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by title, type, or model…"
            maxLength={200}
            className="pl-9"
          />
        </div>
        <Select value={typeFilter} onValueChange={setTypeFilter}>
          <SelectTrigger
            aria-label="Filter generations by type"
            className="w-full sm:w-48"
          >
            <SelectValue placeholder="All types" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All types</SelectItem>
            {types.map((t) => (
              <SelectItem key={t} value={t}>
                {TYPE_LABELS[t] ?? t}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={statusFilter}
          onValueChange={(v) => setStatusFilter(v as typeof statusFilter)}
        >
          <SelectTrigger
            aria-label="Filter generations by status"
            className="w-full sm:w-40"
          >
            <SelectValue placeholder="All statuses" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All statuses</SelectItem>
            <SelectItem value="processing">Processing</SelectItem>
            <SelectItem value="completed">Completed</SelectItem>
            <SelectItem value="failed">Failed</SelectItem>
          </SelectContent>
        </Select>
        <Button type="submit" disabled={filtering || loadingMore}>
          {filtering ? (
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          ) : (
            "Search"
          )}
        </Button>
      </form>

      {emptyState === "error" ? (
        <div
          className="flex flex-col items-center gap-3 rounded-xl border py-12 text-center"
          role="alert"
        >
          <p className="text-destructive text-sm">{loadError}</p>
          <Button
            type="button"
            variant="outline"
            onClick={() => void retryInitialLoad()}
            disabled={filtering}
          >
            {filtering
              ? "Retrying…"
              : emptyState === "error" &&
                  (appliedFilters.query ||
                    appliedFilters.type ||
                    appliedFilters.status !== "all")
                ? "Retry search"
                : "Retry"}
          </Button>
        </div>
      ) : emptyState === "empty" || emptyState === "no-results" ? (
        <div className="text-muted-foreground rounded-xl border py-16 text-center text-sm">
          {emptyState === "empty"
            ? "Nothing here yet \u2014 start your first generation from Create."
            : "No generations match your filters."}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {items.map((g) => (
            <Link
              key={g.id}
              href={`/generations/${g.id}`}
              className="group border-border bg-card hover:border-foreground/30 overflow-hidden rounded-lg border transition-colors"
            >
              <div className="bg-muted relative aspect-square overflow-hidden">
                {g.status === "completed" && g.thumbnail_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={g.thumbnail_url}
                    alt=""
                    className="size-full object-cover"
                  />
                ) : g.status === "completed" &&
                  g.output_url &&
                  !isVideoType(g.type) ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={g.output_url}
                    alt=""
                    className="size-full object-cover"
                  />
                ) : (
                  <div className="flex size-full items-center justify-center">
                    <GenerationStatusBadge
                      status={g.status}
                      errorCode={g.error_code}
                    />
                  </div>
                )}
                {g.status === "completed" && isVideoType(g.type) && (
                  <div className="absolute inset-0 flex items-center justify-center bg-black/0 transition-colors group-hover:bg-black/20">
                    <Play className="size-8 text-white opacity-0 drop-shadow transition-opacity group-hover:opacity-100" />
                  </div>
                )}
              </div>
              <div className="space-y-1 p-2.5">
                <p className="truncate text-sm font-medium">
                  {g.title ?? TYPE_LABELS[g.type] ?? g.type}
                </p>
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground text-xs">
                    {TYPE_LABELS[g.type] ?? g.type}
                  </span>
                  {g.created_at && (
                    <span className="text-muted-foreground text-xs">
                      {formatDistanceToNow(new Date(g.created_at), {
                        addSuffix: true,
                      })}
                    </span>
                  )}
                </div>
              </div>
            </Link>
          ))}
        </div>
      )}

      {hasMore || loadError ? (
        <div
          className="flex flex-col items-center gap-2 pt-2"
          role="status"
          aria-live="polite"
        >
          {loadError ? (
            <p role="alert" className="text-destructive text-sm">
              {loadError}
            </p>
          ) : null}
          {hasMore ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => void loadMore()}
              disabled={loadingMore}
              aria-label="Load older generations"
            >
              {loadingMore ? (
                <>
                  <Loader2
                    aria-hidden="true"
                    className="size-4 animate-spin motion-reduce:animate-none"
                  />
                  Loading…
                </>
              ) : (
                "Load more"
              )}
            </Button>
          ) : null}
          {!loadError && hasMore ? (
            <p className="text-muted-foreground text-xs">
              Showing {items.length} loaded generation
              {items.length === 1 ? "" : "s"}.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
