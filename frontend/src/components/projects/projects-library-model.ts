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

/**
 * Statuses the backend accepts for `POST /projects/{id}/plan-jobs`.
 * Mirrors `app/services/planning.PLANNABLE_STATUSES`.
 */
export const PLANNABLE_PROJECT_STATUSES = [
  "draft",
  "planning",
  "failed",
  "awaiting_approval",
] as const;

/**
 * Whether the project workspace may offer the Director brief.
 *
 * The editable timeline needs completed shots; the Director entry does not. A
 * new empty project must therefore still be able to start a plan, otherwise the
 * storyboard area renders an empty panel with no way in.
 */
export function canStartDirectorPlan(
  status: string,
  shotCount: number,
): boolean {
  if (shotCount > 0) return false;
  return (PLANNABLE_PROJECT_STATUSES as readonly string[]).includes(status);
}

/**
 * Project library status tabs.
 *
 * Every tab maps to exactly one `app.core.constants.ProjectStatus` value (plus
 * the unfiltered `all`), because `GET /projects?status=` accepts one enum value
 * and there is no aggregation contract. The approved frame's four visible tabs
 * (`All Projects`, `In Production`, `Completed`, and its `Archived` slot, which
 * has no backend status and is therefore not fabricated) keep their order and
 * the remaining supported states follow in the same horizontally scrolling tab
 * row, so no supported project state is hidden from discovery.
 */
export const PROJECT_STATUS_TABS = [
  { value: "all", label: "All projects" },
  { value: "generating", label: "In production" },
  { value: "assembling", label: "Assembling" },
  { value: "ready", label: "Completed" },
  { value: "awaiting_approval", label: "Needs review" },
  { value: "planning", label: "Planning" },
  { value: "draft", label: "Draft" },
  { value: "failed", label: "Failed" },
  { value: "cancelled", label: "Cancelled" },
] as const;

export type ProjectStatusFilter =
  (typeof PROJECT_STATUS_TABS)[number]["value"];

const PROJECT_STATUS_FILTERS = new Set<string>(
  PROJECT_STATUS_TABS.map((tab) => tab.value),
);

/** Unknown or absent URL values fall back to the unfiltered library. */
export function normaliseProjectStatusFilter(
  value: string | null | undefined,
): ProjectStatusFilter {
  return value && PROJECT_STATUS_FILTERS.has(value)
    ? (value as ProjectStatusFilter)
    : "all";
}

/** Query parameters accepted by GET /projects; the API does not support sort. */
export function buildProjectListSearch(
  limit: number,
  offset: number,
  query = "",
  status = "",
  cursor: string | null = null,
  archived = false,
) {
  const search = new URLSearchParams({
    limit: String(limit),
  });
  if (cursor) search.set("cursor", cursor);
  else search.set("offset", String(offset));
  if (query.trim()) search.set("q", query.trim());
  if (status) search.set("status", status);
  // Active and archived pages are separate scopes with separate cursors, so
  // the flag is explicit on every request rather than implied by omission.
  if (archived) search.set("archived", "true");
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
