"use client";

import { formatDistanceToNow } from "date-fns/formatDistanceToNow";
import { Loader2, Play, Search, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { listGenerations, type GenerationResult } from "~/actions/generation";
import { GenerationStatusBadge } from "~/components/generation-status-badge";
import { Button } from "~/components/ui/button";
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
      appliedFilters.query ??
      appliedFilters.type ??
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

  const STATUS_TABS: { key: StatusFilter; label: string }[] = [
    { key: "all", label: "All" },
    { key: "processing", label: "Processing" },
    { key: "completed", label: "Completed" },
    { key: "failed", label: "Failed" },
  ];

  return (
    <div className="space-y-4">
      <form
        onSubmit={(event) => void applyFilters(event)}
        className="studio-gallery-bar"
      >
        <div className="studio-filter-tabs" role="group" aria-label="Filter by status">
          {STATUS_TABS.map(({ key, label }) => (
            <button
              key={key}
              type="button"
              aria-pressed={statusFilter === key}
              onClick={() => setStatusFilter(key)}
              className={`studio-filter-tab${statusFilter === key ? " is-active" : ""}`}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="studio-gallery-tools">
          <div className="studio-workspace-search">
            <Search aria-hidden="true" className="size-4" />
            <input
              aria-label="Search generations"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search by title, type, or model…"
              maxLength={200}
            />
          </div>
          <label className="studio-gallery-select">
            <span className="sr-only">Filter generations by type</span>
            <select
              aria-label="Filter generations by type"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
            >
              <option value="all">All types</option>
              {types.map((t) => (
                <option key={t} value={t}>
                  {TYPE_LABELS[t] ?? t}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            disabled={filtering || loadingMore}
            className="studio-action-btn"
          >
            {filtering ? (
              <Loader2 className="size-4 animate-spin" aria-hidden="true" />
            ) : (
              <Search aria-hidden="true" className="size-4" />
            )}
            Search
          </button>
        </div>
      </form>

      {emptyState === "error" ? (
        <div className="studio-empty-panel" role="alert">
          <p className="text-destructive text-sm">{loadError}</p>
          <button
            type="button"
            onClick={() => void retryInitialLoad()}
            disabled={filtering}
            className="studio-action-btn mt-3"
          >
            {filtering
              ? "Retrying…"
              : appliedFilters.query ||
                  appliedFilters.type ||
                  appliedFilters.status !== "all"
                ? "Retry search"
                : "Retry"}
          </button>
        </div>
      ) : emptyState === "empty" || emptyState === "no-results" ? (
        <div className="studio-empty-panel">
          <span className="studio-empty-icon">
            <Sparkles aria-hidden="true" className="size-5" />
          </span>
          <p className="mt-3 text-sm">
            {emptyState === "empty"
              ? "Nothing here yet"
              : "No generations match your filters"}
          </p>
          <p className="text-muted-foreground mx-auto mt-1 max-w-sm text-[12px] leading-[18px]">
            {emptyState === "empty"
              ? "Start your first generation from Create."
              : "Adjust the search or status filter to see more."}
          </p>
        </div>
      ) : (
        <div className="studio-gallery-grid">
          {items.map((g) => (
            <Link
              key={g.id}
              href={`/generations/${g.id}`}
              className="studio-gallery-card"
            >
              <div className="studio-gallery-media">
                {g.status === "completed" && g.thumbnail_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={g.thumbnail_url} alt="" />
                ) : g.status === "completed" &&
                  g.output_url &&
                  !isVideoType(g.type) ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={g.output_url} alt="" />
                ) : (
                  <GenerationStatusBadge
                    status={g.status}
                    errorCode={g.error_code}
                  />
                )}
                <div className="studio-gallery-chips">
                  <span className="studio-gallery-chip">
                    {TYPE_LABELS[g.type] ?? g.type}
                  </span>
                  <span
                    className={`studio-gallery-chip ${
                      g.status === "completed"
                        ? "is-success"
                        : g.status === "failed"
                          ? "is-danger"
                          : "is-warning"
                    }`}
                  >
                    {g.status}
                  </span>
                </div>
                {g.status === "completed" && isVideoType(g.type) ? (
                  <div className="studio-gallery-overlay">
                    <span className="studio-gallery-play">
                      <Play aria-hidden="true" className="size-5" />
                    </span>
                  </div>
                ) : null}
              </div>
              <div className="studio-gallery-body">
                <span className="studio-gallery-title">
                  {g.title ?? TYPE_LABELS[g.type] ?? g.type}
                </span>
                <span className="studio-gallery-meta">
                  {g.created_at ? (
                    <span>
                      {formatDistanceToNow(new Date(g.created_at), {
                        addSuffix: true,
                      })}
                    </span>
                  ) : null}
                </span>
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
