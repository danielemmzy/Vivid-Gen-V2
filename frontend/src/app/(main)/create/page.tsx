import { getCreditBalance } from "~/actions/credits";
import { listGenerations, type GenerationResult } from "~/actions/generation";
import { getModelCatalog } from "~/actions/models";
import { listProjects, type Project } from "~/actions/projects";
import {
  StudioWorkbench,
  type WorkbenchJob,
  type WorkbenchRender,
} from "~/components/create/studio-workbench";

export const dynamic = "force-dynamic";

const ACTIVE_PROJECT_STATUSES = new Set([
  "planning",
  "processing",
  "rendering",
  "generating",
  "queued",
]);

function projectStatus(project: Project): string {
  if (project.latest_render?.status === "rendering") return "rendering";
  if (project.latest_render?.status === "preparing") return "preparing";
  if (project.status === "processing") return "processing";
  return project.status || "planning";
}

function projectProgress(project: Project): number | null {
  const progress = (project.latest_render as { progress?: number | null } | null)?.progress;
  return typeof progress === "number" ? Math.round(progress) : null;
}

function generationProgress(generation: GenerationResult): number | null {
  const progress = (generation as { progress?: number | null }).progress;
  return typeof progress === "number" ? Math.round(progress) : null;
}

export default async function CreatePage({
  searchParams,
}: {
  searchParams?: Promise<{ prompt?: string }>;
}) {
  const params = searchParams ? await searchParams : {};
  const initialPrompt = typeof params.prompt === "string" ? params.prompt : "";

  const [catalog, balance, projects, generations] = await Promise.all([
    getModelCatalog().catch(() => ({ models: [] })),
    getCreditBalance().catch(() => null),
    listProjects(8, 0).catch(() => ({ projects: [] as Project[] })),
    listGenerations(8).catch(() => ({ generations: [] as GenerationResult[] })),
  ]);

  const modelsReady = catalog.models.filter((model) => model.provider_configured).length;

  const jobs: WorkbenchJob[] = [
    ...projects.projects
      .filter(
        (project) =>
          ACTIVE_PROJECT_STATUSES.has(project.status) || project.latest_render !== null,
      )
      .map((project) => ({
        id: project.id,
        title: project.title || "Untitled project",
        status: projectStatus(project),
        kind: "project" as const,
        progress: projectProgress(project),
        detail: project.aspect_ratio ?? "16:9",
      })),
    ...generations.generations
      .filter((generation) => generation.status === "processing")
      .map((generation) => ({
        id: generation.id,
        title: generation.title ?? `${generation.type} generation`,
        status: generation.status,
        kind: "generation" as const,
        progress: generationProgress(generation),
        detail: generation.model_id,
      })),
  ];

  const completed = generations.generations.filter(
    (generation) => generation.status === "completed" && generation.output_url,
  );

  const renders: WorkbenchRender[] = completed.map((generation) => ({
    id: generation.id,
    title: generation.title ?? `${generation.type} render`,
    href: `/generations/${generation.id}`,
    thumbnailUrl: generation.thumbnail_url,
    meta: generation.type.replace(/_/g, " "),
    duration: generation.duration_seconds ? `${generation.duration_seconds}s` : null,
  }));

  const newest = completed[0];

  return (
    <StudioWorkbench
      activeMode="director"
      initialPrompt={initialPrompt}
      modelsReady={modelsReady}
      creditBalance={balance?.credits ?? null}
      jobs={jobs}
      renders={renders}
      latestOutput={
        newest?.output_url
          ? { url: newest.output_url, type: newest.type === "image" ? "image" : "video" }
          : null
      }
    />
  );
}
