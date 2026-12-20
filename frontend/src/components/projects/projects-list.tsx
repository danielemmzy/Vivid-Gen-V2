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
} from "~/components/ui/select";
import {
  getProjectLibraryState,
  getProjectSummary,
} from "~/components/projects/projects-library-model";

// Status groups exposed by GET /projects (backend enum-validated). The frames
// show four tabs; V2 keeps real backend groups and maps them onto that shape.
const STATUS_TABS = [
  { value: "all", label: "All projects" },
  { value: "generating", label: "In production" },
  { value: "ready", label: "Completed" },
  { value: "awaiting_approval", label: "Needs review" },
] as const;

const PAGE_SIZE = 50;

export function ProjectsList({
  projects,
  initialHasMore = false,
  initialNextCursor = null,
}: {
  projects: Project[];
  initialHasMore?: boolean;
  initialNextCursor?: string | null;
}) {
  const [items, setItems] = useState(projects);
  const [hasMore, setHasMore] = useState(initialHasMore);
  const [nextCursor, setNextCursor] = useState(initialNextCursor);
  const requestInFlight = useRef(false);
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
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [appliedStatus, setAppliedStatus] = useState("");
  const [searching, setSearching] = useState(false);
  const filteredProjects = items;
  const libraryState = getProjectLibraryState(
    filteredProjects,
    appliedQuery,
    appliedStatus,
  );

  async function searchProjects(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    setSearching(true);
    setLoadError(null);
    const nextQuery = query.trim();
    const nextStatus = status === "all" ? "" : status;
    try {
      const result = await listProjects(PAGE_SIZE, 0, nextQuery, nextStatus);
      setItems(result.projects);
      setHasMore(result.has_more);
      setNextCursor(result.next_cursor);
      setAppliedQuery(nextQuery);
      setAppliedStatus(nextStatus);
    } catch (err) {
      setLoadError(
        err instanceof Error
          ? err.message
          : "Couldn’t search projects. Try again.",
      );
    } finally {
      requestInFlight.current = false;
      setSearching(false);
    }
  }

  // Tab click applies the status group immediately, keeping the current query.
  // Guarded by the same in-flight lock so a stale response cannot overwrite a
  // newer tab selection.
  async function selectStatus(nextStatus: string) {
    if (requestInFlight.current || nextStatus === status) return;
    requestInFlight.current = true;
    setStatus(nextStatus);
    setSearching(true);
    setLoadError(null);
    const nextQuery = query.trim();
    const backendStatus = nextStatus === "all" ? "" : nextStatus;
    try {
      const result = await listProjects(PAGE_SIZE, 0, nextQuery, backendStatus);
      setItems(result.projects);
      setHasMore(result.has_more);
      setNextCursor(result.next_cursor);
      setAppliedQuery(nextQuery);
      setAppliedStatus(backendStatus);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Couldn’t filter projects. Try again.",
      );
    } finally {
      requestInFlight.current = false;
      setSearching(false);
    }
  }

  async function clearSearch() {
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    setQuery("");
    setStatus("all");
    setSearching(true);
    setLoadError(null);
    try {
      const result = await listProjects(PAGE_SIZE, 0);
      setItems(result.projects);
      setHasMore(result.has_more);
      setNextCursor(result.next_cursor);
      setAppliedQuery("");
      setAppliedStatus("");
    } catch (err) {
      setLoadError(
        err instanceof Error
          ? err.message
          : "Couldn’t reload projects. Try again.",
      );
    } finally {
      requestInFlight.current = false;
      setSearching(false);
    }
  }

  async function loadMore() {
    if (requestInFlight.current || !hasMore) return;
    if (!nextCursor) {
      setLoadError("Refresh the project library before loading another page.");
      return;
    }
    requestInFlight.current = true;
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
      );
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
      setLoadError(
        err instanceof Error
          ? err.message
          : "Couldn\u2019t load more projects. Try again.",
      );
    } finally {
      requestInFlight.current = false;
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
            const active = status === tab.value;
            return (
              <button
                key={tab.value}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => void selectStatus(tab.value)}
                disabled={searching || loadingMore}
                className={`studio-tab${active ? " is-active" : ""}`}
              >
                {tab.label}
              </button>
            );
          })}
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
              onClick={() => void clearSearch()}
              disabled={searching || loadingMore}
            >
              Clear
            </button>
          ) : null}
        </form>
      </div>

      {libraryState === "empty" ? (
        <div className="studio-empty-panel">
          <span className="studio-empty-icon" aria-hidden="true">
            <Clapperboard className="size-6" />
          </span>
          <p className="text-foreground mt-4 text-base font-medium">
            No production projects yet
          </p>
          <p className="text-muted-foreground mx-auto mt-2 max-w-md text-[13px] leading-relaxed">
            Create your first cinematic production workbench, or start from a
            brief with the AI Director to draft a shot breakdown first.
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
            No projects match those filters.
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
            onClick={() => void clearSearch()}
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
