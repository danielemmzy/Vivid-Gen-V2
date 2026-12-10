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
