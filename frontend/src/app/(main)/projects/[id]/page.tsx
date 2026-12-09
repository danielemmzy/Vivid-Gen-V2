import { getProject } from "~/actions/projects";
import { getModelCatalog } from "~/actions/models";
import { ProjectDetail } from "~/components/projects/project-detail";

export default async function ProjectDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ view?: string }>;
}) {
  const [{ id }, query] = await Promise.all([params, searchParams]);
  const [project, { models }] = await Promise.all([getProject(id), getModelCatalog()]);
  const isStoryboard = project.status === "awaiting_approval" && Boolean(project.production_plan);
  const canEdit =
    Boolean(project.edit_unlocked) &&
    project.shots.some((shot) => shot.status === "completed" && Boolean(shot.generation_id));
  const editing = query.view === "edit" && canEdit;
  return (
    <div className={isStoryboard || editing ? "w-full p-3 sm:p-5 lg:p-6" : "mx-auto max-w-3xl p-6"}>
      <ProjectDetail project={project} models={models} view={editing ? "edit" : "overview"} />
    </div>
  );
}
