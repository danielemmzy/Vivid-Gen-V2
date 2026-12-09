"use client";

import { Loader2, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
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

const PAGE_SIZE = 50;

export function ProjectsList({
  projects,
  initialHasMore = false,
}: {
  projects: Project[];
  initialHasMore?: boolean;
}) {
  const [items, setItems] = useState(projects);
  const [hasMore, setHasMore] = useState(initialHasMore);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [appliedStatus, setAppliedStatus] = useState("");
  const [searching, setSearching] = useState(false);
  const filteredProjects = items;

  async function searchProjects(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSearching(true);
    setLoadError(null);
    const nextQuery = query.trim();
    const nextStatus = status === "all" ? "" : status;
    try {
      const result = await listProjects(PAGE_SIZE, 0, nextQuery, nextStatus);
      setItems(result.projects);
      setHasMore(result.has_more);
      setAppliedQuery(nextQuery);
      setAppliedStatus(nextStatus);
    } catch (err) {
      setLoadError(
        err instanceof Error
          ? err.message
          : "Couldn’t search projects. Try again.",
      );
    } finally {
      setSearching(false);
    }
  }

  async function clearSearch() {
    setQuery("");
    setStatus("all");
    setSearching(true);
    setLoadError(null);
    try {
      const result = await listProjects(PAGE_SIZE, 0);
      setItems(result.projects);
      setHasMore(result.has_more);
      setAppliedQuery("");
      setAppliedStatus("");
    } catch (err) {
      setLoadError(
        err instanceof Error
          ? err.message
          : "Couldn’t reload projects. Try again.",
      );
    } finally {
      setSearching(false);
    }
  }

  async function loadMore() {
    setLoadingMore(true);
    setLoadError(null);
    try {
      // Offset-paged, newest first. A project created between pages can shift
      // the offset, so results are de-duplicated by id before appending.
      const next = await listProjects(
        PAGE_SIZE,
        items.length,
        appliedQuery,
        appliedStatus,
      );
      setItems((current) => {
        const seen = new Set(current.map((project) => project.id));
        return [
          ...current,
          ...next.projects.filter((project) => !seen.has(project.id)),
        ];
      });
      setHasMore(next.has_more);
    } catch (err) {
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
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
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
              aria-label="Search all projects"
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
              className="w-full sm:w-44"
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
          <Button type="submit" disabled={searching || loadingMore}>
            {searching ? "Searching…" : "Search"}
          </Button>
          {appliedQuery || appliedStatus ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => void clearSearch()}
              disabled={searching || loadingMore}
            >
              Clear
            </Button>
          ) : null}
        </form>
        <NewProjectDialog />
      </div>

      {items.length === 0 && !appliedQuery && !appliedStatus ? (
        <div className="text-muted-foreground rounded-xl border py-16 text-center text-sm">
          <p className="text-foreground text-base font-medium">
            No projects yet
          </p>
          <p className="mx-auto mt-2 max-w-md px-4">
            Start with a free AI storyboard, review and edit it, then decide
            whether to generate the video. Generation always requires a separate
            quote and approval.
          </p>
          <div className="mt-5">
            <Button asChild>
              <Link href="/create/text-to-video">Create a storyboard</Link>
            </Button>
          </div>
        </div>
      ) : filteredProjects.length === 0 ? (
        <div className="text-muted-foreground rounded-xl border py-16 text-center text-sm">
          No projects match those filters.
          {hasMore ? (
            <p className="mt-2 text-xs">
              Older projects aren&apos;t loaded yet.
            </p>
          ) : null}
        </div>
      ) : (
        <div className="divide-border overflow-hidden rounded-xl border">
          {filteredProjects.map((p) => (
            <Link
              key={p.id}
              href={`/projects/${p.id}`}
              className="hover:bg-muted flex flex-col items-start gap-3 border-b px-4 py-3 transition-colors last:border-b-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-medium">{p.title}</p>
                {p.description && (
                  <p className="text-muted-foreground truncate text-xs">
                    {p.description}
                  </p>
                )}
              </div>
              <div className="flex w-full flex-wrap items-center justify-between gap-2 sm:w-auto sm:shrink-0 sm:justify-start sm:gap-3">
                <span className="text-muted-foreground font-data text-xs">
                  {p.aspect_ratio} · {p.resolution}
                </span>
                <ProjectStatusBadge status={p.status} />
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
        <Button size="sm">
          <Plus className="size-4" />
          New project
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New project</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <Input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Project title"
            maxLength={200}
          />
          <Textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description"
            rows={3}
          />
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
