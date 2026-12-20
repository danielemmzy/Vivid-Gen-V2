import type { Project } from "~/actions/projects";

const STATUS_LABELS: Record<string, string> = {
  draft: "Draft",
  planning: "Planning",
  awaiting_approval: "Needs review",
  cancelled: "Cancelled",
  generating: "Generating",
  assembling: "Assembling",
  ready: "Ready",
  failed: "Failed",
};

export type ProjectLibraryState = "empty" | "no-results" | "results";

/** Query parameters accepted by GET /projects; the API does not support sort. */
export function buildProjectListSearch(
  limit: number,
  offset: number,
  query = "",
  status = "",
  cursor: string | null = null,
) {
  const search = new URLSearchParams({
    limit: String(limit),
  });
  if (cursor) search.set("cursor", cursor);
  else search.set("offset", String(offset));
  if (query.trim()) search.set("q", query.trim());
  if (status) search.set("status", status);
  return search.toString();
}

export function getProjectStatusLabel(status: string) {
  return (
    STATUS_LABELS[status] ??
    status
      .replaceAll("_", " ")
      .replace(/\b\w/g, (character) => character.toUpperCase())
  );
}

type ProjectSummaryInput = Pick<Project, "aspect_ratio" | "resolution"> & {
  production_plan: { duration_seconds?: number | null } | null;
};

export function getProjectSummary(project: ProjectSummaryInput) {
  const summary = [`${project.aspect_ratio} · ${project.resolution}`];
  const duration = project.production_plan?.duration_seconds;
  if (typeof duration === "number" && duration > 0)
    summary.push(`${duration}s`);
  return summary;
}

export function getProjectLibraryState(
  projects: ReadonlyArray<unknown>,
  query: string,
  status: string,
): ProjectLibraryState {
  if (projects.length > 0) return "results";
  return query.trim() || status ? "no-results" : "empty";
}
