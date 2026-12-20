"use client";

import { ArrowUpRight, FolderOpen, Loader2, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { createProject, listProjects, type Project } from "~/actions/projects";
import { ProjectStatusBadge } from "~/components/projects/status-badges";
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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "~/components/ui/select";
import {
  getProjectLibraryState,
  getProjectSummary,
} from "~/components/projects/projects-library-model";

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
    <div className="space-y-4">
      <div className="bg-card/40 flex flex-col gap-3 rounded-xl border p-3 sm:flex-row sm:items-end sm:justify-between sm:p-4">
        <form
          onSubmit={(event) => void searchProjects(event)}
          className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row"
        >
          <div className="relative min-w-0 flex-1">
            <Search
              aria-hidden="true"
              className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2"
            />
            <Input
              aria-label="Search projects"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search all projects…"
              className="pl-9"
              maxLength={200}
            />
          </div>
          <Select value={status} onValueChange={setStatus}>
            <SelectTrigger
              aria-label="Filter projects by status"
              className="min-h-11 w-full sm:min-h-9 sm:w-44"
            >
              <SelectValue placeholder="All statuses" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All statuses</SelectItem>
              <SelectItem value="draft">Draft</SelectItem>
              <SelectItem value="planning">Planning</SelectItem>
              <SelectItem value="awaiting_approval">Needs review</SelectItem>
              <SelectItem value="cancelled">Cancelled</SelectItem>
              <SelectItem value="generating">Generating</SelectItem>
              <SelectItem value="assembling">Assembling</SelectItem>
              <SelectItem value="ready">Ready</SelectItem>
              <SelectItem value="failed">Failed</SelectItem>
            </SelectContent>
          </Select>
          <Button
            type="submit"
            className="min-h-11 sm:min-h-9"
            disabled={searching || loadingMore}
          >
            {searching ? "Searching…" : "Search"}
          </Button>
          {appliedQuery || appliedStatus ? (
            <Button
              type="button"
              variant="outline"
              className="min-h-11 sm:min-h-9"
              onClick={() => void clearSearch()}
              disabled={searching || loadingMore}
            >
              Clear
            </Button>
          ) : null}
        </form>
        <NewProjectDialog />
      </div>

      {libraryState === "empty" ? (
        <div className="rounded-xl border border-dashed px-5 py-16 text-center text-sm">
          <FolderOpen
            className="text-primary mx-auto size-8"
            aria-hidden="true"
          />
          <p className="text-foreground mt-4 text-base font-medium">
            No projects yet
          </p>
          <p className="text-muted-foreground mx-auto mt-2 max-w-md">
            Start with a free AI storyboard, review and edit it, then decide
            whether to generate the video. Generation always requires a separate
            quote and approval.
          </p>
          <div className="mt-5">
            <Button asChild className="min-h-11">
              <Link href="/create/text-to-video">Create a storyboard</Link>
            </Button>
          </div>
        </div>
      ) : libraryState === "no-results" ? (
        <div className="rounded-xl border border-dashed px-5 py-16 text-center text-sm">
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
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {filteredProjects.map((p) => (
            <Link
              key={p.id}
              href={`/projects/${p.id}`}
              className="group bg-card/40 hover:border-primary/60 hover:bg-muted/40 focus-visible:ring-primary flex min-h-40 flex-col justify-between rounded-xl border p-4 transition-colors focus-visible:ring-2 focus-visible:outline-none sm:p-5"
            >
              <div className="space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <span className="bg-primary/10 text-primary grid size-9 shrink-0 place-items-center rounded-lg">
                    <FolderOpen className="size-4" aria-hidden="true" />
                  </span>
                  <ProjectStatusBadge status={p.status} />
                </div>
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold">{p.title}</p>
                  {p.description ? (
                    <p className="text-muted-foreground mt-1 line-clamp-2 text-xs leading-relaxed">
                      {p.description}
                    </p>
                  ) : (
                    <p className="text-muted-foreground mt-1 text-xs">
                      Storyboard project
                    </p>
                  )}
                </div>
              </div>
              <div className="text-muted-foreground mt-5 flex items-center justify-between gap-3 text-xs">
                <span className="font-data truncate">
                  {getProjectSummary(p).join(" · ")}
                </span>
                <span className="text-foreground inline-flex shrink-0 items-center gap-1 font-medium">
                  Open <ArrowUpRight className="size-3.5" aria-hidden="true" />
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

function NewProjectDialog() {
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
        <Button size="sm" className="min-h-11 sm:min-h-9">
          <Plus className="size-4" />
          New project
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
