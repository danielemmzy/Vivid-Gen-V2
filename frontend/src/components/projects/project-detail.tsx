"use client";

import { formatDistanceToNow } from "date-fns/formatDistanceToNow";
import { Clapperboard, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import {
  addShot,
  archiveProject,
  cancelProject,
  unarchiveProject,
  createCharacter,
  listShotVersions,
  selectShotVersion,
} from "~/actions/projects";
import type {
  Character,
  EditorShotVersion,
  Project,
  Shot,
} from "~/actions/projects";
import { repurposeAsShorts } from "~/actions/workflows";
import type { CatalogModel } from "~/actions/models";
import type { BrandKit } from "~/actions/brand-kits";
import { ExportsSection } from "~/components/projects/exports-section";
import { ProductionDagPanel } from "~/components/projects/production-dag-panel";
import { ProductionBudgetPanel } from "~/components/projects/production-budget-panel";
import { ProductionSettlementPanel } from "~/components/projects/production-settlement-panel";
import { EditorWorkspace } from "~/components/projects/editor/editor-workspace";
import { FileDropInput } from "~/components/file-drop-input";
import { PlanProgress } from "~/components/projects/plan-progress";
import { RenameProjectDialog } from "~/components/projects/rename-project-dialog";
import { PlanReview } from "~/components/projects/plan-review";
import { DirectorBriefForm } from "~/components/projects/director-brief-form";
import { ProductionProgress } from "~/components/projects/production-progress";
import {
  ProjectStatusBadge,
  ShotStatusBadge,
} from "~/components/projects/status-badges";
import { isInFlight } from "~/components/generation-status-badge";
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
import { useDirectUpload } from "~/hooks/use-direct-upload";
import { useProjectPoll } from "~/hooks/use-project-poll";
import { cn } from "~/lib/utils";
import { canSelectShotVersion } from "~/lib/shot-version-picker";
import { canStartDirectorPlan } from "~/components/projects/projects-library-model";

// gap-closure: matches backend/app/core/constants.py::ProjectStatus —
// only these states are actually cancellable server-side (see
// MovieService.cancel_project).
const CANCELLABLE_PROJECT_STATUSES = new Set([
  "draft",
  "planning",
  "awaiting_approval",
  "generating",
  "assembling",
]);

export function ProjectDetail({
  project: initialProject,
  models,
  view = "overview",
}: {
  project: Project & { shots: Shot[]; characters: Character[] };
  models: CatalogModel[];
  brandKits?: BrandKit[];
  view?: "overview" | "edit";
}) {
  const router = useRouter();
  // gap-closure: previously this page fetched once server-side with no
  // polling at all, despite ProductionProgress claiming "This updates
  // automatically — no need to refresh". See hooks/use-project-poll.ts.
  //
  // The editor route runs its own GET /projects/{id} loop
  // (editor-workspace.tsx) because it also needs to react to render jobs;
  // keeping this one enabled too meant two identical 4 s pollers on the same
  // page. Disable this one only when the editor is actually rendered —
  // `?view=edit` on a project that has not unlocked editing still renders the
  // overview and still needs this poller.
  const initialCanEdit =
    Boolean(initialProject.edit_unlocked) &&
    initialProject.shots.some(
      (shot) => shot.status === "completed" && Boolean(shot.generation_id),
    );
  const editorOwnsPolling = view === "edit" && initialCanEdit;
  const project = useProjectPoll(initialProject, {
    enabled: !editorOwnsPolling,
  });
  const canEdit =
    Boolean(project.edit_unlocked) &&
    project.shots.some(
      (shot) => shot.status === "completed" && Boolean(shot.generation_id),
    );
  // Planning authority is separate from editor authority: the editable timeline
  // needs completed shots, the Director brief does not. Gating the brief behind
  // `canEdit` left a new project with "No scenes yet" and no way to enter the
  // Director at all.
  const canPlan = canStartDirectorPlan(project.status, project.shots.length);
  const editing = view === "edit" && canEdit;
  const [sceneQuery, setSceneQuery] = useState("");

  // Planning runs in the ARQ worker now (POST /projects/{id}/plan-jobs), so the
  // click returns immediately and this screen shows the job's honest state
  // instead of freezing through the model call. A job that failed with no plan
  // and no shots also lands here, so the user gets the reasons and a retry
  // rather than an empty project page.
  //
  // Requires a job row on purpose: projects left in `planning` by the old
  // synchronous endpoint have nothing to poll, and showing them a waiting
  // screen would be an endless spinner. They fall through to the normal page.
  const planningJob = project.planning_job ?? null;
  const planningInFlight =
    planningJob?.status === "queued" || planningJob?.status === "running";
  const planningFailed =
    planningJob?.status === "failed" &&
    !project.production_plan &&
    project.shots.length === 0;
  if ((planningInFlight || planningFailed) && !project.production_plan) {
    return (
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="font-display text-2xl font-semibold">
              {project.title}
            </h1>
            {project.description && (
              <p className="text-muted-foreground mt-1 text-sm">
                {project.description}
              </p>
            )}
          </div>
          <ProjectStatusBadge status={project.status} />
        </div>
        <PlanProgress projectId={project.id} initialJob={planningJob} />
      </div>
    );
  }

  // The AI Director path (POST /plan) leaves the project here, with a plan
  // stored but no shots created yet - review/edit before anything is
  // created, matching spec section 53. Projects created the manual way
  // (the "New project" dialog on /projects) never enter this state.
  if (project.status === "awaiting_approval" && project.production_plan) {
    return (
      <div className="studio-workspace">
        <div className="studio-workspace-head">
          <div className="studio-workspace-ident">
            <span className="studio-workspace-state">
              <span className="studio-stat-dot" aria-hidden="true" />
              {project.status.replaceAll("_", " ")}
            </span>
            <span className="studio-workspace-sep">/</span>
            <span className="studio-workspace-code">
              {project.id.slice(0, 8).toUpperCase()}
            </span>
            <div>
              <h1 className="font-display text-lg leading-[22px] font-semibold tracking-tight normal-case">
                {project.title}
              </h1>
              <span className="studio-group-sub">
                {project.production_plan.scenes.length} planned scenes ·{" "}
                {project.production_plan.duration_seconds}s ·{" "}
                {project.production_plan.aspect_ratio}
              </span>
            </div>
          </div>
          <div className="studio-workspace-actions">
            <span className="studio-workspace-meta">
              Plan review · nothing rendered yet
            </span>
            <ProjectStatusBadge status={project.status} />
          </div>
        </div>
        <div className="pt-5">
          <PlanReview
            projectId={project.id}
            initialPlan={project.production_plan}
            models={models}
            characters={project.characters}
          />
        </div>
      </div>
    );
  }

  const hasShots = project.shots.length > 0;
  const shotGroups = (() => {
    const groups = new Map<
      string,
      { label: string; sceneNumber: number | null; shots: Shot[] }
    >();
    for (const shot of [...project.shots].sort(
      (a, b) => a.order_index - b.order_index,
    )) {
      const sceneNumber = shot.scene_number ?? null;
      const key =
        sceneNumber === null ? `manual-${shot.id}` : `scene-${sceneNumber}`;
      const group = groups.get(key) ?? {
        label:
          sceneNumber === null
            ? `Clip ${shot.order_index + 1}`
            : `Scene ${sceneNumber}`,
        sceneNumber,
        shots: [],
      };
      group.shots.push(shot);
      groups.set(key, group);
    }
    return [...groups.values()];
  })();
  const showProgress =
    hasShots ||
    ["generating", "assembling", "ready", "failed"].includes(project.status);

  if (editing) {
    return (
      <div className="space-y-4">
        <ProjectViewTabs
          projectId={project.id}
          canEdit={canEdit}
          active="edit"
        />
        <EditorWorkspace project={project} />
      </div>
    );
  }

  return (
    <div className="studio-workspace">
      <div className="studio-workspace-head">
        <div className="studio-workspace-ident">
          <span className="studio-workspace-state">
            <span className="studio-stat-dot" aria-hidden="true" />
            {project.status.replaceAll("_", " ")}
          </span>
          <span className="studio-workspace-sep">/</span>
          <span className="studio-workspace-code">
            {project.id.slice(0, 8).toUpperCase()}
          </span>
          <div>
            <h1 className="font-display text-lg leading-[22px] font-semibold tracking-tight normal-case">
              {project.title}
            </h1>
            <span className="studio-group-sub">
              {project.shots.length} scene{project.shots.length === 1 ? "" : "s"} ·{" "}
              {project.aspect_ratio} · {project.resolution}
            </span>
          </div>
          <RenameProjectDialog
            projectId={project.id}
            title={project.title}
            description={project.description}
          />
          <span className="studio-workspace-meta">
            <strong>{project.characters.length}</strong> characters
          </span>
        </div>
        <div className="studio-workspace-actions">
          {canEdit && (
            <Link href={`/projects/${project.id}?view=edit`} className="studio-ws-btn">
              <Clapperboard aria-hidden="true" className="size-4" />
              Edit script
              {project.timeline_revision ? (
                <span className="studio-ws-count">r{project.timeline_revision}</span>
              ) : null}
            </Link>
          )}
          <Link href="#scenes" className="studio-ws-btn">
            Storyboard
          </Link>
          <ProjectStatusBadge status={project.status} />
          <ArchiveProjectButton
            projectId={project.id}
            archived={Boolean(project.archived_at)}
          />
          {CANCELLABLE_PROJECT_STATUSES.has(project.status) && (
            <CancelProjectButton projectId={project.id} />
          )}
          {canEdit && (
            <Link
              href={`/projects/${project.id}?view=edit`}
              className="studio-ws-btn is-primary"
            >
              Continue editing
            </Link>
          )}
        </div>
      </div>

      <div className="studio-workspace-tabs">
        <div className="studio-workspace-tabs-left">
          <div className="studio-workspace-tabgroup">
            <Link
              href={`/projects/${project.id}`}
              aria-current="page"
              className="studio-workspace-tab is-active"
            >
              <Clapperboard aria-hidden="true" className="size-4" />
              Storyboard
            </Link>
            {canEdit ? (
              <Link
                href={`/projects/${project.id}?view=edit`}
                className="studio-workspace-tab"
              >
                Timeline
              </Link>
            ) : null}
            <a href="#assets" className="studio-workspace-tab">
              Assets
            </a>
          </div>
          <div className="studio-group-meta">
            <span>
              <strong>{shotGroups.length}</strong> group
              {shotGroups.length === 1 ? "" : "s"}
            </span>
            <span>
              <strong>{project.shots.length}</strong> scenes
            </span>
          </div>
        </div>
        <div className="studio-workspace-search">
          <Search aria-hidden="true" className="size-4" />
          <input
            type="search"
            value={sceneQuery}
            onChange={(event) => setSceneQuery(event.target.value)}
            placeholder="Search scenes"
            aria-label="Search scenes"
          />
        </div>
      </div>

      <div className="studio-workspace-grid">
        <div className="studio-workspace-scenes">
          {showProgress && (
            <section className="studio-card is-tight">
              <div className="studio-card-head">
                <h2 className="studio-card-title">Production</h2>
                <span className="studio-card-badge">{project.status}</span>
              </div>
              <ProductionProgress status={project.status} shots={project.shots} />
            </section>
          )}

          {project.status === "failed" && project.current_production_id && (
            <ProductionSettlementPanel
              productionId={project.current_production_id}
            />
          )}

          {project.current_production_id &&
            (project.status === "failed" ||
              project.shots.some((shot) => shot.status === "failed")) && (
              <ProductionDagPanel
                productionId={project.current_production_id}
                active={project.status === "generating" || project.status === "failed"}
              />
            )}

          <div id="scenes" className="flex flex-col gap-4">
            {hasShots ? (
              shotGroups
                .filter((group) => {
                  const needle = sceneQuery.trim().toLowerCase();
                  if (!needle) return true;
                  return group.shots.some((shot) =>
                    shot.prompt.toLowerCase().includes(needle),
                  );
                })
                .map((group, groupIndex) => {
                  const plannedSeconds = group.shots.reduce(
                    (sum, shot) =>
                      sum + (shot.timeline_duration_seconds ?? shot.duration_seconds),
                    0,
                  );
                  return (
                    <section key={`${group.label}-${groupIndex}`}>
                      <div className="studio-group-head">
                        <div className="studio-group-ident">
                          <span className="studio-group-badge">
                            {group.sceneNumber === null
                              ? `CLIP ${groupIndex + 1}`
                              : `SCENE ${String(group.sceneNumber).padStart(2, "0")}`}
                          </span>
                          <div>
                            <h2 className="studio-group-title">{group.label}</h2>
                            <span className="studio-group-sub">
                              {group.shots.length} shot
                              {group.shots.length === 1 ? "" : "s"} · {plannedSeconds}s
                              timeline
                            </span>
                          </div>
                        </div>
                        <div className="studio-group-meta">
                          <span>
                            <strong>
                              {
                                group.shots.filter((shot) => shot.status === "completed")
                                  .length
                              }
                            </strong>
                            /{group.shots.length} rendered
                          </span>
                        </div>
                      </div>
                      <div className="studio-scene-grid mt-3">
                        {group.shots.map((shot, shotIndex) => (
                          <ShotRow
                            key={shot.id}
                            projectId={project.id}
                            projectFraming={{
                              aspect_ratio: project.aspect_ratio,
                              resolution: project.resolution,
                            }}
                            shot={shot}
                            index={shotIndex + 1}
                          />
                        ))}
                      </div>
                    </section>
                  );
                })
            ) : (
              <>
                {canPlan ? (
                  <DirectorBriefForm
                    projectId={project.id}
                    initialPrompt={project.description ?? ""}
                    aspectRatio={project.aspect_ratio}
                    resolution={project.resolution}
                  />
                ) : (
                  <div className="studio-empty-panel">
                    <span className="studio-empty-icon">
                      <Clapperboard aria-hidden="true" className="size-5" />
                    </span>
                    <p className="mt-3 text-sm">No scenes yet</p>
                    <p className="text-muted-foreground mx-auto mt-1 max-w-sm text-[12px] leading-[18px]">
                      {project.status === "cancelled"
                        ? "This project was cancelled, so a new Director plan cannot be started on it. Create a new project to keep working."
                        : "This project has no storyboard yet."}
                    </p>
                  </div>
                )}
              </>
            )}
          </div>

          {project.status === "failed" && project.error_message && (
            <p className="studio-notice is-error">{project.error_message}</p>
          )}
        </div>

        <aside className="studio-workspace-rail" aria-label="Production detail">
          {project.output_url && (
            <section className="studio-card is-tight">
              <div className="studio-card-head">
                <h2 className="studio-card-title">Master output</h2>
                <span className="studio-card-badge">ready</span>
              </div>
              <video src={project.output_url} controls className="w-full rounded" />
              <RepurposeButton projectId={project.id} />
            </section>
          )}

          {project.current_production_id && (
            <section className="studio-card is-tight">
              <div className="studio-card-head">
                <h2 className="studio-card-title">Quote &amp; budget</h2>
                <span className="studio-card-badge">bound</span>
              </div>
              <ProductionBudgetPanel
                productionId={project.current_production_id}
              />
            </section>
          )}

          <section id="assets" className="studio-card is-tight">
            <div className="studio-card-head">
              <h2 className="studio-card-title">Characters</h2>
              <AddCharacterDialog
                onCreated={() => router.refresh()}
                projectId={project.id}
              />
            </div>
            {project.characters.length === 0 ? (
              <p className="text-muted-foreground text-[12px] leading-[18px]">
                No characters added yet. Add one to keep a consistent identity
                across shots.
              </p>
            ) : (
              <div className="studio-ref-chips">
                {project.characters.map((c) => (
                  <span key={c.id} className="studio-ref-chip">
                    {c.name}
                  </span>
                ))}
              </div>
            )}
            <AddShotDialog
              projectId={project.id}
              characters={project.characters}
            />
          </section>

          {project.status === "ready" && (
            <section className="studio-card is-tight">
              <div className="studio-card-head">
                <h2 className="studio-card-title">Exports</h2>
              </div>
              <ExportsSection projectId={project.id} />
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}

function ProjectViewTabs({
  projectId,
  canEdit,
  active,
}: {
  projectId: string;
  canEdit: boolean;
  active: "overview" | "edit";
}) {
  const base = "rounded-md px-3 py-1.5 text-sm transition-colors";
  return (
    <nav
      aria-label="Project views"
      className="bg-muted/50 inline-flex items-center gap-1 rounded-lg border p-1"
    >
      <Link
        href={`/projects/${projectId}`}
        aria-current={active === "overview" ? "page" : undefined}
        className={cn(
          base,
          active === "overview"
            ? "bg-background text-foreground shadow-sm"
            : "text-muted-foreground hover:text-foreground",
        )}
      >
        Overview
      </Link>
      {canEdit ? (
        <Link
          href={`/projects/${projectId}?view=edit`}
          aria-current={active === "edit" ? "page" : undefined}
          className={cn(
            base,
            active === "edit"
              ? "bg-background text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          Edit
        </Link>
      ) : (
        <span
          aria-disabled="true"
          title="Edit unlocks when the project has a completed clip"
          className={cn(
            base,
            "text-muted-foreground cursor-not-allowed opacity-50",
          )}
        >
          Edit
        </span>
      )}
    </nav>
  );
}

function CancelProjectButton({ projectId }: { projectId: string }) {
  const [cancelling, setCancelling] = useState(false);
  const [confirming, setConfirming] = useState(false);

  async function onCancel() {
    setCancelling(true);
    try {
      await cancelProject(projectId);
      toast.success(
        "Project cancelled \u2014 any unspent credits were refunded.",
      );
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't cancel this project.",
      );
    } finally {
      setCancelling(false);
      setConfirming(false);
    }
  }

  if (confirming) {
    return (
      <div className="flex items-center gap-1">
        <Button
          size="sm"
          variant="destructive"
          onClick={() => void onCancel()}
          disabled={cancelling}
        >
          {cancelling ? "Cancelling\u2026" : "Confirm cancel"}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => setConfirming(false)}
          disabled={cancelling}
        >
          Never mind
        </Button>
      </div>
    );
  }

  return (
    <Button size="sm" variant="outline" onClick={() => setConfirming(true)}>
      Cancel
    </Button>
  );
}

function ArchiveProjectButton({
  projectId,
  archived,
}: {
  projectId: string;
  archived: boolean;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);

  async function run() {
    setBusy(true);
    try {
      if (archived) {
        await unarchiveProject(projectId);
        toast.success("Project restored to the active library.");
      } else {
        await archiveProject(projectId);
        toast.success("Project archived. It is kept in the archive with its renders.");
      }
      setConfirming(false);
      router.refresh();
    } catch (err) {
      // A restore conflict is an expected rule outcome (PD-77), not a crash.
      toast.error(
        err instanceof Error
          ? err.message
          : archived
            ? "Couldn't restore this project."
            : "Couldn't archive this project.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (confirming) {
    return (
      <div className="flex items-center gap-1">
        <Button size="sm" variant="outline" onClick={() => void run()} disabled={busy}>
          {busy
            ? archived
              ? "Restoring…"
              : "Archiving…"
            : archived
              ? "Confirm restore"
              : "Confirm archive"}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => setConfirming(false)}
          disabled={busy}
        >
          Never mind
        </Button>
      </div>
    );
  }

  return (
    <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
      {archived ? "Restore" : "Archive"}
    </Button>
  );
}

function RepurposeButton({ projectId }: { projectId: string }) {
  const [submitting, setSubmitting] = useState(false);

  async function onRepurpose() {
    setSubmitting(true);
    try {
      const result = await repurposeAsShorts(projectId);
      toast.success(
        `Created ${result.clips.length} short clip${result.clips.length === 1 ? "" : "s"}.`,
      );
    } catch (err) {
      toast.error(
        err instanceof Error
          ? err.message
          : "Couldn't generate shorts from this video.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Button
      variant="outline"
      size="sm"
      onClick={() => void onRepurpose()}
      disabled={submitting}
    >
      <Clapperboard className="size-4" />
      {submitting ? "Finding highlights\u2026" : "Repurpose as Shorts"}
    </Button>
  );
}

function ShotRow({
  projectId,
  projectFraming,
  shot,
  index,
}: {
  projectId: string;
  projectFraming: { aspect_ratio: string; resolution: string };
  shot: Shot;
  index: number;
}) {
  const router = useRouter();
  const canRegenerate = shot.status === "completed" || shot.status === "failed";
  const versionCount = new Set(
    [...shot.generation_history, shot.generation_id].filter(Boolean),
  ).size;
  const [showVersions, setShowVersions] = useState(false);

  const outputUrl = (shot as { output_url?: string | null }).output_url ?? null;
  const statusLabel = shot.status.replaceAll("_", " ");

  return (
    <article className={`studio-scene-card${shot.status === "completed" ? " is-active" : ""}`}>
      <div className="studio-scene-media">
        {outputUrl && shot.status === "completed" ? (
          <video src={outputUrl} muted playsInline preload="metadata" />
        ) : (
          <Clapperboard aria-hidden="true" className="size-6" />
        )}
        <div className="studio-scene-badges">
          <span className="studio-scene-badge">S{index}</span>
          <span className="studio-scene-badge is-status">{statusLabel}</span>
        </div>
        <span className="studio-scene-duration">
          {shot.timeline_duration_seconds != null &&
          Math.abs(shot.timeline_duration_seconds - shot.duration_seconds) > 0.01
            ? `${shot.timeline_duration_seconds}s · ${shot.duration_seconds}s gen`
            : `${shot.duration_seconds}s`}
        </span>
      </div>
      <div className="studio-scene-body">
        <p className="studio-scene-title">{shot.prompt}</p>
        <p className="studio-scene-desc">
          {[
            shot.continuity_mode && shot.continuity_mode !== "none"
              ? shot.continuity_mode.replaceAll("_", " ")
              : null,
            shot.camera_notes,
            versionCount > 1 ? `v${versionCount}` : null,
          ]
            .filter(Boolean)
            .join(" · ") || "No camera or continuity notes"}
        </p>
        <div className="studio-scene-foot">
          <span>
            {shot.status === "pending"
              ? "Needs confirmed quote"
              : canRegenerate
                ? "New attempt needs a quote"
                : "Planned"}
          </span>
          <span className="studio-scene-actions">
            <ShotStatusBadge status={shot.status} />
            {versionCount > 1 && (
              <button
                type="button"
                onClick={() => setShowVersions((v) => !v)}
                className="studio-inline-btn is-accent"
              >
                {showVersions ? "Hide" : `v${versionCount}`}
              </button>
            )}
          </span>
        </div>
      </div>
      {showVersions && versionCount > 1 && (
        <div className="px-3 pb-3">
          <VersionBrowser
            projectId={projectId}
            shot={shot}
            shotNumber={index}
            framing={projectFraming}
            onClose={() => setShowVersions(false)}
            onSelected={() => router.refresh()}
          />
        </div>
      )}
    </article>
  );
}

function VersionBrowser({
  projectId,
  shot,
  shotNumber,
  framing,
  onClose,
  onSelected,
}: {
  projectId: string;
  shot: Shot;
  shotNumber: number;
  framing: { aspect_ratio: string; resolution: string };
  onClose: () => void;
  onSelected: () => void;
}) {
  const [versions, setVersions] = useState<EditorShotVersion[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selecting, setSelecting] = useState<string | null>(null);

  async function loadVersions() {
    setLoadError(null);
    try {
      const result = await listShotVersions(projectId, shot.id);
      setVersions(result.versions);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Couldn't load clip versions.",
      );
    }
  }

  useEffect(() => {
    void loadVersions();
    // This panel is mounted for one shot and unmounted when closed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, shot.id]);

  async function onSelect(generationId: string) {
    setSelecting(generationId);
    try {
      await selectShotVersion(projectId, shot.id, generationId);
      toast.success("Switched to that version.");
      onSelected();
      onClose();
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't switch to that version.",
      );
    } finally {
      setSelecting(null);
    }
  }

  const total = versions?.length ?? 0;

  /** One real label per version state; nothing is inferred beyond the API. */
  function versionState(version: EditorShotVersion) {
    if (version.selected)
      return { label: "Active master", tone: "is-active" as const };
    if (isInFlight(version.status))
      return { label: "Processing", tone: "is-processing" as const };
    if (version.status === "failed")
      return { label: "Failed", tone: "is-failed" as const };
    return { label: "Archived", tone: "is-archived" as const };
  }

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="studio-version-sheet">
        <div className="studio-version-handle" aria-hidden="true" />
        <DialogHeader className="space-y-1 text-left">
          <span className="studio-kicker">
            Shot {shotNumber}
            <span aria-hidden="true"> / </span>
            Versions
          </span>
          <DialogTitle className="text-base">
            Version picker
            <span className="studio-page-count ml-2">
              {total > 0 ? `${total} saved` : "loading"}
            </span>
          </DialogTitle>
        </DialogHeader>

        <p className="studio-scene-desc line-clamp-2">{shot.prompt}</p>

        <div className="studio-spec-grid">
          <div className="studio-spec-tile">
            <span className="studio-spec-label">Aspect</span>
            <span className="studio-spec-value">
              {framing.aspect_ratio}
              <span className="studio-spec-sub">{framing.resolution}</span>
            </span>
          </div>
          <div className="studio-spec-tile">
            <span className="studio-spec-label">Duration</span>
            <span className="studio-spec-value">
              {shot.duration_seconds}s
              {shot.timeline_duration_seconds != null &&
              Math.abs(shot.timeline_duration_seconds - shot.duration_seconds) >
                0.01 ? (
                <span className="studio-spec-sub">
                  {shot.timeline_duration_seconds}s in timeline
                </span>
              ) : null}
            </span>
          </div>
          <div className="studio-spec-tile">
            <span className="studio-spec-label">Versions</span>
            <span className="studio-spec-value">
              {total > 0 ? total : "—"}
              <span className="studio-spec-sub">newest first</span>
            </span>
          </div>
          <div className="studio-spec-tile">
            <span className="studio-spec-label">Shot status</span>
            <span className="studio-spec-value">
              <ShotStatusBadge status={shot.status} />
            </span>
          </div>
        </div>

        {loadError ? (
          <div className="flex flex-wrap items-center gap-2 text-sm" role="alert">
            <span className="text-destructive">{loadError}</span>
            <Button
              size="sm"
              variant="outline"
              onClick={() => void loadVersions()}
            >
              Try again
            </Button>
          </div>
        ) : versions === null ? (
          <p className="text-muted-foreground text-sm" role="status">
            Loading versions…
          </p>
        ) : versions.length === 0 ? (
          <p className="text-muted-foreground text-sm">
            No saved versions are available yet. Generate this shot to create the
            first version.
          </p>
        ) : (
          <div
            className="studio-version-reel"
            role="list"
            aria-label="Shot versions, newest first"
          >
            {versions.map((version, index) => {
              const canSelect = canSelectShotVersion(version, selecting !== null);
              const state = versionState(version);
              return (
                <article
                  key={version.id}
                  role="listitem"
                  className={`studio-version-card ${state.tone}${
                    version.selected ? " is-current" : ""
                  }`}
                >
                  <div className="studio-version-media">
                    {version.thumbnail_url ? (
                      // Signed thumbnails come from the authenticated versions endpoint.
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={version.thumbnail_url}
                        alt={`Preview of version ${total - index}`}
                      />
                    ) : (
                      <span className="studio-version-media-empty">
                        <Clapperboard className="size-4" aria-hidden="true" />
                        No preview
                      </span>
                    )}
                    <span className="studio-version-badge">{state.label}</span>
                  </div>
                  <div className="studio-version-body">
                    <span className="studio-version-title">
                      v{total - index}
                      <span className="studio-version-status">
                        {version.status}
                      </span>
                    </span>
                    <span className="studio-version-meta">
                      {version.duration_seconds
                        ? `${version.duration_seconds.toFixed(1)}s`
                        : "duration unknown"}
                      {version.created_at
                        ? ` · ${formatDistanceToNow(new Date(version.created_at), {
                            addSuffix: true,
                          })}`
                        : ""}
                    </span>
                    <Button
                      size="sm"
                      variant={version.selected ? "secondary" : "outline"}
                      className="w-full"
                      disabled={!canSelect}
                      onClick={() => void onSelect(version.id)}
                    >
                      {selecting === version.id
                        ? "Switching…"
                        : version.selected
                          ? "Current master"
                          : version.status !== "completed"
                            ? "Unavailable"
                            : "Set as master cut"}
                    </Button>
                  </div>
                </article>
              );
            })}
          </div>
        )}

        <p className="studio-version-note">
          Switching the master cut changes what the timeline and renders use. Only
          completed versions can be selected; earlier versions stay saved.
        </p>
      </DialogContent>
    </Dialog>
  );
}

function AddCharacterDialog({
  projectId,
  onCreated,
}: {
  projectId: string;
  onCreated: (c: Character) => void;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const { upload, uploading } = useDirectUpload();

  async function onCreate() {
    if (!name.trim() || files.length === 0) {
      toast.error("A name and at least one reference image are required.");
      return;
    }
    setSubmitting(true);
    try {
      const keys = await Promise.all(
        files.map((f) => upload(f, "characterReference")),
      );
      const character = await createCharacter(projectId, {
        name,
        reference_s3_keys: keys,
      });
      onCreated(character);
      setOpen(false);
      setName("");
      setFiles([]);
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't create that character.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  const busy = submitting || uploading;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline">
          <Plus className="size-4" />
          Add character
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add character</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Character name"
            maxLength={120}
          />
          <FileDropInput
            accept="image/*"
            label="Reference photo (up to 6 can be added via the backend; one at a time here)"
            preview="image"
            onFile={(f) => setFiles(f ? [f] : [])}
          />
        </div>
        <DialogFooter>
          <Button onClick={() => void onCreate()} disabled={busy}>
            {uploading
              ? "Uploading\u2026"
              : submitting
                ? "Creating\u2026"
                : "Add character"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function AddShotDialog({
  projectId,
  characters,
}: {
  projectId: string;
  characters: Character[];
}) {
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [cameraNotes, setCameraNotes] = useState("");
  const [duration, setDuration] = useState(5);
  const [selectedCharacters, setSelectedCharacters] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);

  function toggleCharacter(id: string) {
    setSelectedCharacters((prev) =>
      prev.includes(id) ? prev.filter((c) => c !== id) : [...prev, id],
    );
  }

  async function onCreate() {
    if (!prompt.trim()) {
      toast.error("Describe the shot first.");
      return;
    }
    setSubmitting(true);
    try {
      await addShot(projectId, {
        prompt,
        camera_notes: cameraNotes || undefined,
        duration_seconds: duration,
        character_ids: selectedCharacters,
      });
      setOpen(false);
      setPrompt("");
      setCameraNotes("");
      setSelectedCharacters([]);
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Couldn't add that shot.",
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
          Add shot
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add shot</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <Textarea
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Describe this shot\u2026"
            rows={3}
            maxLength={2000}
          />
          <Input
            value={cameraNotes}
            onChange={(e) => setCameraNotes(e.target.value)}
            placeholder="Camera notes (optional)"
            maxLength={500}
          />
          <div>
            <p className="mb-2 text-xs font-medium">Duration</p>
            <div className="flex flex-wrap gap-2">
              {[3, 5, 8, 10, 15].map((d) => (
                <button
                  key={d}
                  onClick={() => setDuration(d)}
                  className={cn(
                    "rounded-md border px-3 py-1.5 text-sm transition-colors",
                    duration === d
                      ? "border-foreground bg-foreground text-background"
                      : "border-border hover:border-foreground/40",
                  )}
                >
                  {d}s
                </button>
              ))}
            </div>
          </div>
          {characters.length > 0 && (
            <div>
              <p className="mb-2 text-xs font-medium">
                Characters in this shot
              </p>
              <div className="flex flex-wrap gap-2">
                {characters.map((c) => (
                  <button
                    key={c.id}
                    onClick={() => toggleCharacter(c.id)}
                    className={cn(
                      "rounded-full border px-3 py-1 text-xs transition-colors",
                      selectedCharacters.includes(c.id)
                        ? "border-foreground bg-foreground text-background"
                        : "border-border hover:border-foreground/40",
                    )}
                  >
                    {c.name}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button onClick={() => void onCreate()} disabled={submitting}>
            {submitting ? "Adding\u2026" : "Add shot"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
