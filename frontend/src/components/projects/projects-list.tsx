"use client";

import {
  ArrowUpRight,
  Clapperboard,
  Loader2,
  Plus,
  Search,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { createProject, listProjects, type Project } from "~/actions/projects";
import {
  PROJECT_STATUS_LABEL,
} from "~/components/projects/status-badges";
import { Button } from "~/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "~/components/ui/dialog";
import { Input } from "~/components/ui/input";
import { Textarea } from "~/components/ui/textarea";
import {
  beginIdempotentAction,
  completeIdempotentAction,
} from "~/lib/idempotency-key";
import {
  getProjectLibraryState,
  getProjectSummary,
  normaliseProjectStatusFilter,
  PROJECT_STATUS_TABS,
  type ProjectStatusFilter,
} from "~/components/projects/projects-library-model";

const STATUS_TABS = PROJECT_STATUS_TABS;
type StatusFilter = ProjectStatusFilter;
const normaliseStatus = normaliseProjectStatusFilter;

const PAGE_SIZE = 50;

export function ProjectsList({
  projects,
  initialHasMore = false,
  initialNextCursor = null,
  initialQuery = "",
  initialStatus = "all",
  initialArchived = false,
}: {
  projects: Project[];
  initialHasMore?: boolean;
  initialNextCursor?: string | null;
  initialQuery?: string;
  initialStatus?: string;
  /** Archive view: a separate page scope bound to its own cursor (0028). */
  initialArchived?: boolean;
}) {
  const [items, setItems] = useState(projects);
  const [hasMore, setHasMore] = useState(initialHasMore);
  const [nextCursor, setNextCursor] = useState(initialNextCursor);
  // `requestSeq` is the stale-response guard: only the newest request may
  // commit rows, cursor or applied filter. Rapid tab changes therefore never
  // block each other and an older response can never overwrite newer state.
  const requestSeq = useRef(0);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchInputRef.current?.focus();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [query, setQuery] = useState(initialQuery);
  // `status` is the *applied* filter and the single authority for the rows,
  // the cursor and the highlighted tab. `pendingStatus` is only the requested
  // tab while its request is in flight, so a failure restores the applied tab.
  const [status, setStatus] = useState<StatusFilter>(normaliseStatus(initialStatus));
  const [pendingStatus, setPendingStatus] = useState<StatusFilter | null>(null);
  const [archived, setArchived] = useState(initialArchived);
  const [appliedQuery, setAppliedQuery] = useState(initialQuery);
  const [appliedStatus, setAppliedStatus] = useState(
    initialStatus === "all" ? "" : initialStatus,
  );
  const [searching, setSearching] = useState(false);
  const [retryFilter, setRetryFilter] = useState<StatusFilter | null>(null);
  const filteredProjects = items;
  const libraryState = getProjectLibraryState(
    filteredProjects,
    appliedQuery,
    appliedStatus,
  );
  const activeTab = pendingStatus ?? status;

  /**
   * One retrieval path for search, tab selection and clear. Rows, continuation
   * cursor and applied filter are committed together, only after the request
   * succeeded and only for the newest request.
   */
  async function applyFilter({
    nextQuery,
    nextStatus,
    failureMessage,
    pendingTab,
    nextArchived = archived,
  }: {
    nextQuery: string;
    nextStatus: StatusFilter;
    failureMessage: string;
    pendingTab?: StatusFilter;
    nextArchived?: boolean;
  }) {
    const seq = (requestSeq.current += 1);
    const backendStatus = nextStatus === "all" ? "" : nextStatus;
    if (pendingTab) setPendingStatus(pendingTab);
    setSearching(true);
    setLoadError(null);
    setRetryFilter(null);
    try {
      // The archive scope is committed together with the rows and cursor, so a
      // failed archive switch can never leave the wrong list on screen.
      const result = await listProjects(
        PAGE_SIZE,
        0,
        nextQuery,
        backendStatus,
        null,
        nextArchived,
      );
      if (seq !== requestSeq.current) return;
      setItems(result.projects);
      setHasMore(result.has_more);
      setNextCursor(result.next_cursor);
      setAppliedQuery(nextQuery);
      setAppliedStatus(backendStatus);
      setStatus(nextStatus);
      setArchived(nextArchived);
    } catch (err) {
      if (seq !== requestSeq.current) return;
      // Applied filter, rows and cursor stay exactly as they were; the failed
      // tab is offered for an explicit retry instead of staying highlighted.
      setLoadError(err instanceof Error ? err.message : failureMessage);
      setRetryFilter(nextStatus);
    } finally {
      if (seq === requestSeq.current) {
        setSearching(false);
        setPendingStatus(null);
      }
    }
  }

  function searchProjects(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void applyFilter({
      nextQuery: query.trim(),
      nextStatus: status,
      failureMessage: "Couldn’t search projects. Try again.",
    });
  }

  // Tab click keeps the current query in the input but applies only the tab
  // that succeeded.
  function selectStatus(nextStatus: StatusFilter) {
    if (nextStatus === status && !loadError) return;
    void applyFilter({
      nextQuery: query.trim(),
      nextStatus,
      failureMessage: "Couldn’t filter projects. Try again.",
      pendingTab: nextStatus,
    });
  }

  function clearSearch() {
    setQuery("");
    void applyFilter({
      nextQuery: "",
      nextStatus: "all",
      failureMessage: "Couldn’t reload projects. Try again.",
      pendingTab: "all",
    });
  }

  async function loadMore() {
    if (searching || !hasMore) return;
    if (!nextCursor) {
      setLoadError("Refresh the project library before loading another page.");
      return;
    }
    // A continuation belongs to the applied filter; a search/tab change
    // invalidates it (the seq guard keeps the stale page from landing).
    const seq = requestSeq.current;
    setLoadingMore(true);
    setLoadError(null);
    try {
      // Server continuation is stable across newer inserts/deletions and is
      // bound to this owner and the applied filters, not the loaded row count.
      const next = await listProjects(
        PAGE_SIZE,
        0,
        appliedQuery,
        appliedStatus,
        nextCursor,
        archived,
      );
      if (seq !== requestSeq.current) return;
      setItems((current) => {
        const seen = new Set(current.map((project) => project.id));
        return [
          ...current,
          ...next.projects.filter((project) => !seen.has(project.id)),
        ];
      });
      setHasMore(next.has_more);
      setNextCursor(next.next_cursor);
    } catch (err) {
      if (seq !== requestSeq.current) return;
      setLoadError(
        err instanceof Error
          ? err.message
          : "Couldn\u2019t load more projects. Try again.",
      );
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <div className="space-y-5">
      {/* Frame grammar (projects_library_1/2): segmented status tabs with a
          live search field and grid/list affordance. Counts are omitted because
          the API returns pages, not account-wide aggregates; inventing them
          would be false data. */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div
          className="studio-tabbar flex flex-wrap items-center gap-1"
          role="tablist"
          aria-label="Filter projects by status group"
        >
          {STATUS_TABS.map((tab) => {
            const active = !archived && activeTab === tab.value;
            const failedHere = !searching && retryFilter === tab.value;
            return (
              <button
                key={tab.value}
                type="button"
                role="tab"
                aria-selected={active}
                aria-controls="project-grid"
                onClick={() => selectStatus(tab.value)}
                className={`studio-tab${active ? " is-active" : ""}${
                  active && searching ? " is-pending" : ""
                }${failedHere ? " is-failed" : ""}`}
              >
                {tab.label}
                {failedHere ? (
                  <span className="sr-only"> (filter failed, retry available)</span>
                ) : null}
              </button>
            );
          })}
          {/* The approved frame's fourth tab. It is backed by the real
              archive scope (0028) rather than invented, and archived rows stay
              out of every active page. */}
          <button
            type="button"
            role="tab"
            aria-selected={archived}
            aria-controls="project-grid"
            onClick={() =>
              void applyFilter({
                nextQuery: "",
                nextStatus: "all",
                failureMessage: "Couldn’t open the archive. Try again.",
                pendingTab: "all",
                nextArchived: !archived,
              })
            }
            className={`studio-tab${archived ? " is-active" : ""}${
              archived && searching ? " is-pending" : ""
            }`}
          >
            {archived ? "Back to library" : "Archived"}
          </button>
        </div>
        <form
          onSubmit={(event) => void searchProjects(event)}
          className="flex min-w-0 items-center gap-2"
        >
          <div className="relative min-w-0 flex-1">
            <Search
              aria-hidden="true"
              className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2"
            />
            <Input
              aria-label="Search projects"
              ref={searchInputRef}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search productions…"
              className="h-9 pr-14 pl-8 text-[13px]"
              maxLength={200}
            />
            <kbd className="studio-kbd" aria-hidden="true">
              ⌘K
            </kbd>
          </div>
          <button
            type="submit"
            className="studio-btn-secondary h-9"
            disabled={searching || loadingMore}
          >
            {searching ? "Searching…" : "Search"}
          </button>
          {appliedQuery || appliedStatus ? (
            <button
              type="button"
              className="studio-btn-ghost h-9"
              onClick={clearSearch}
              disabled={searching || loadingMore}
            >
              Clear
            </button>
          ) : null}
        </form>
      </div>

      <div
        id="project-grid"
        role="tabpanel"
        aria-busy={searching || loadingMore}
        aria-live="polite"
      >
      {libraryState === "empty" ? (
        <div className="studio-empty-panel">
          <span className="studio-empty-icon" aria-hidden="true">
            <Clapperboard className="size-6" />
          </span>
          <p className="text-foreground mt-4 text-base font-medium">
            {archived ? "Nothing archived yet" : "No production projects yet"}
          </p>
          <p className="text-muted-foreground mx-auto mt-2 max-w-md text-[13px] leading-relaxed">
            {archived
              ? "Archived productions keep their clips, renders and history. Archive a project from its workspace to move it here."
              : "Create your first cinematic production workbench, or start from a brief with the AI Director to draft a shot breakdown first."}
          </p>
          <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
            <NewProjectDialog />
            <Link
              href="/create/text-to-video"
              className="studio-btn-secondary h-9"
            >
              Launch AI Director brief
            </Link>
          </div>
        </div>
      ) : libraryState === "no-results" ? (
        <div className="studio-empty-panel">
          <Search
            className="text-muted-foreground mx-auto size-8"
            aria-hidden="true"
          />
          <p className="text-foreground mt-4 text-base font-medium">
            {archived
              ? "No archived projects match those filters."
              : "No projects match those filters."}
          </p>
          <p className="text-muted-foreground mx-auto mt-2 max-w-md">
            Try a different title, description, or project status.
          </p>
          {hasMore ? (
            <p className="text-muted-foreground mt-2 text-xs">
              Older projects aren&apos;t loaded yet.
            </p>
          ) : null}
          <Button
            type="button"
            variant="outline"
            className="mt-5 min-h-11"
            onClick={clearSearch}
            disabled={searching || loadingMore}
          >
            Clear filters
          </Button>
        </div>
      ) : (
        <div className="studio-project-grid">
          {filteredProjects.map((p) => (
            <Link
              key={p.id}
              href={`/projects/${p.id}`}
              className="studio-project-card group"
            >
              <span className="studio-project-media">
                <span className="studio-project-chip">
                  {PROJECT_STATUS_LABEL[p.status] ?? p.status}
                </span>
                <span className="studio-project-media-icon" aria-hidden="true">
                  <Clapperboard className="size-6" />
                </span>
              </span>
              <span className="studio-project-body">
                <span className="studio-project-title">{p.title}</span>
                <span className="studio-project-desc">
                  {p.description ?? "Storyboard project"}
                </span>
                <span className="studio-project-foot">
                  <span className="studio-chip-mono">
                    {getProjectSummary(p).join(" · ")}
                  </span>
                  <span className="studio-project-action">
                    Open
                    <ArrowUpRight className="size-3.5" aria-hidden="true" />
                  </span>
                </span>
              </span>
            </Link>
          ))}
        </div>
      )}

      </div>

      {hasMore || loadError ? (
        <div
          className="flex flex-col items-center gap-2 pt-2"
          role="status"
          aria-live="polite"
        >
          {loadError ? (
            <div className="flex flex-col items-center gap-2">
              <p role="alert" className="text-destructive text-sm">
                {loadError}
              </p>
              {retryFilter ? (
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-9"
                  onClick={() => selectStatus(retryFilter)}
                  disabled={searching}
                >
                  Retry filter
                </Button>
              ) : null}
            </div>
          ) : null}
          {hasMore ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => void loadMore()}
              disabled={loadingMore}
              aria-label="Load older projects"
              className="min-h-11"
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
              Showing {items.length} loaded project
              {items.length === 1 ? "" : "s"}.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function NewProjectDialog({ label = "New project" }: { label?: string } = {}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function onCreate() {
    if (!title.trim()) {
      toast.error("Give the project a title.");
      return;
    }
    setSubmitting(true);
    try {
      const input = {
        title,
        description: description || undefined,
      };
      const scope = "projects:create:manual";
      const idempotencyKey = await beginIdempotentAction(scope, input);
      const project = await createProject({ ...input, idempotencyKey });
      completeIdempotentAction(scope, idempotencyKey);
      setOpen(false);
      setTitle("");
      setDescription("");
      router.push(`/projects/${project.id}`);
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't create the project.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" className="min-h-9">
          <Plus className="size-4" />
          {label}
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New project</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <div className="space-y-1">
            <label className="text-sm font-medium" htmlFor="new-project-title">
              Project title
            </label>
            <Input
              id="new-project-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Give your project a name"
              maxLength={200}
            />
          </div>
          <div className="space-y-1">
            <label
              className="text-sm font-medium"
              htmlFor="new-project-description"
            >
              Description{" "}
              <span className="text-muted-foreground">(optional)</span>
            </label>
            <Textarea
              id="new-project-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="What is this project about?"
              rows={3}
            />
          </div>
        </div>
        <DialogFooter>
          <Button onClick={() => void onCreate()} disabled={submitting}>
            {submitting ? "Creating\u2026" : "Create project"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
