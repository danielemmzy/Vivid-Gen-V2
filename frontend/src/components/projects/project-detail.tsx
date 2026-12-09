"use client";

import { Clapperboard, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import {
  beginIdempotentAction,
  completeIdempotentAction,
} from "~/lib/idempotency-key";
import {
  addShot,
  cancelProject,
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
import { ProductionProgress } from "~/components/projects/production-progress";
import {
  ProjectStatusBadge,
  ShotStatusBadge,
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
import { useDirectUpload } from "~/hooks/use-direct-upload";
import { useProjectPoll } from "~/hooks/use-project-poll";
import { cn } from "~/lib/utils";
import { canSelectShotVersion } from "~/lib/shot-version-picker";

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
  const editing = view === "edit" && canEdit;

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
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <ProjectStatusBadge status={project.status} />
        </div>
        <PlanReview
          projectId={project.id}
          initialPlan={project.production_plan}
          models={models}
          characters={project.characters}
        />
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
    <div className="space-y-8">
      <ProjectViewTabs
        projectId={project.id}
        canEdit={canEdit}
        active="overview"
      />
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-1">
            <h1 className="font-display text-2xl font-semibold">
              {project.title}
            </h1>
            <RenameProjectDialog
              projectId={project.id}
              title={project.title}
              description={project.description}
            />
          </div>
          {project.description && (
            <p className="text-muted-foreground mt-1 text-sm">
              {project.description}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {canEdit && (
            <Button asChild size="sm">
              <Link href={`/projects/${project.id}?view=edit`}>
                <Clapperboard className="size-4" />
                Edit video
              </Link>
            </Button>
          )}
          <ProjectStatusBadge status={project.status} />
          {CANCELLABLE_PROJECT_STATUSES.has(project.status) && (
            <CancelProjectButton projectId={project.id} />
          )}
        </div>
      </div>

      {showProgress && (
        <ProductionProgress status={project.status} shots={project.shots} />
      )}
      {project.status === "failed" && project.current_production_id && (
        <ProductionSettlementPanel
          productionId={project.current_production_id}
        />
      )}
      {canEdit && (
        <div className="bg-card flex flex-col gap-3 rounded-xl border p-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="text-sm font-medium">Edit the generated video</p>
            <p className="text-muted-foreground mt-1 text-xs">
              Reorder or trim the generated clips, add text and audio, preview
              the result, then render a new final video.
            </p>
          </div>
          <Button asChild>
            <Link href={`/projects/${project.id}?view=edit`}>
              <Clapperboard className="size-4" />
              Edit video
            </Link>
          </Button>
        </div>
      )}

      {project.current_production_id &&
        (project.status === "failed" ||
          project.shots.some((shot) => shot.status === "failed")) && (
          <section
            className="border-warning/40 bg-warning/5 rounded-xl border p-4"
            role="status"
          >
            <h2 className="text-sm font-medium">
              A new attempt needs a confirmed quote
            </h2>
            <p className="text-muted-foreground mt-1 text-sm">
              Your completed shots remain saved. Vivid cannot safely price and
              confirm another attempt yet, so retry is paused.
            </p>
          </section>
        )}
      {showProgress && project.current_production_id && (
        <details className="bg-card rounded-xl border">
          <summary className="cursor-pointer list-none px-4 py-3 text-sm font-medium [&::-webkit-details-marker]:hidden">
            Production details
            <span className="text-muted-foreground ml-2 text-xs font-normal">
              budget and task graph
            </span>
          </summary>
          <div className="space-y-4 border-t p-4">
            <ProductionBudgetPanel
              productionId={project.current_production_id}
            />
            <ProductionDagPanel
              productionId={project.current_production_id}
              active={["generating", "assembling"].includes(project.status)}
            />
          </div>
        </details>
      )}

      {project.status === "generating" &&
        project.shots.some((s) => s.status === "pending") && (
          <section
            className="border-warning/40 bg-warning/5 rounded-xl border p-4"
            aria-labelledby="generation-quote-unavailable"
          >
            <h2
              id="generation-quote-unavailable"
              className="text-sm font-medium"
            >
              Video generation is paused
            </h2>
            <p className="text-muted-foreground mt-1 text-sm">
              Vivid cannot show and lock a confirmed credit quote for this
              production yet. Your storyboard and shots are saved; no video
              generation has started from this screen.
            </p>
          </section>
        )}

      {project.status === "ready" && project.output_url && (
        <div className="space-y-3">
          <video
            src={project.output_url}
            controls
            className="w-full rounded-xl border"
          />
          <RepurposeButton projectId={project.id} />
        </div>
      )}
      {project.status === "failed" && project.error_message && (
        <p className="text-destructive rounded-lg border p-3 text-sm">
          {project.error_message}
        </p>
      )}

      {project.status === "ready" && <ExportsSection projectId={project.id} />}

      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-medium">Characters</h2>
          <AddCharacterDialog
            onCreated={() => router.refresh()}
            projectId={project.id}
          />
        </div>
        {project.characters.length === 0 ? (
          <p className="text-muted-foreground text-xs">
            No characters added yet. Add one to keep a consistent identity
            across shots.
          </p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {project.characters.map((c) => (
              <span
                key={c.id}
                className="bg-muted rounded-full px-3 py-1 text-xs"
              >
                {c.name}
              </span>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-medium">Shots</h2>
          <AddShotDialog
            projectId={project.id}
            characters={project.characters}
          />
        </div>
        {project.shots.length === 0 ? (
          <div className="text-muted-foreground rounded-xl border py-10 text-center text-sm">
            No shots yet. Add one to start building this video.
          </div>
        ) : (
          <div className="space-y-3">
            {shotGroups.map((group, groupIndex) => {
              const plannedSeconds = group.shots.reduce(
                (sum, shot) =>
                  sum +
                  (shot.timeline_duration_seconds ?? shot.duration_seconds),
                0,
              );
              return (
                <details
                  key={`${group.label}-${groupIndex}`}
                  open={groupIndex === 0}
                  className="group bg-card rounded-xl border"
                >
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 [&::-webkit-details-marker]:hidden">
                    <span className="text-sm font-medium">{group.label}</span>
                    <span className="text-muted-foreground text-xs">
                      {group.shots.length} clip
                      {group.shots.length === 1 ? "" : "s"} · {plannedSeconds}s
                      timeline
                    </span>
                  </summary>
                  <div className="space-y-2 border-t p-3">
                    {group.shots.map((shot) => (
                      <ShotRow
                        key={shot.id}
                        projectId={project.id}
                        shot={shot}
                      />
                    ))}
                  </div>
                </details>
              );
            })}
          </div>
        )}
      </section>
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

function ShotRow({ projectId, shot }: { projectId: string; shot: Shot }) {
  const router = useRouter();
  const canRegenerate = shot.status === "completed" || shot.status === "failed";
  const versionCount = new Set(
    [...shot.generation_history, shot.generation_id].filter(Boolean),
  ).size;
  const [showVersions, setShowVersions] = useState(false);

  return (
    <div className="space-y-2 rounded-lg border p-3">
      <div className="flex items-center justify-between gap-4">
        <div className="min-w-0">
          <p className="truncate text-sm">{shot.prompt}</p>
          <p className="text-muted-foreground text-xs">
            {shot.timeline_duration_seconds != null &&
            Math.abs(shot.timeline_duration_seconds - shot.duration_seconds) >
              0.01
              ? `${shot.timeline_duration_seconds}s timeline · ${shot.duration_seconds}s generated`
              : `${shot.duration_seconds}s`}
            {shot.continuity_mode && shot.continuity_mode !== "none"
              ? ` · ${shot.continuity_mode.replaceAll("_", " ")}`
              : ""}
            {shot.camera_notes ? ` · ${shot.camera_notes}` : ""}
            {versionCount > 1 ? ` · v${versionCount}` : ""}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <ShotStatusBadge status={shot.status} />
          {shot.status === "pending" && (
            <span className="text-muted-foreground text-xs">
              Waiting for a confirmed quote
            </span>
          )}
          {canRegenerate && (
            <span className="text-muted-foreground text-xs">
              New attempts need a confirmed quote
            </span>
          )}
          {/* gap-closure: POST /shots/{id}/select-version has worked on
              the backend since scene versioning shipped (migration
              0004_scene_versioning.py) — there was simply no UI for it. */}
          {versionCount > 1 && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setShowVersions((v) => !v)}
            >
              {showVersions ? "Hide versions" : `${versionCount} versions`}
            </Button>
          )}
        </div>
      </div>
      {showVersions && versionCount > 1 && (
        <VersionBrowser
          projectId={projectId}
          shot={shot}
          onClose={() => setShowVersions(false)}
          onSelected={() => router.refresh()}
        />
      )}
    </div>
  );
}

function VersionBrowser({
  projectId,
  shot,
  onClose,
  onSelected,
}: {
  projectId: string;
  shot: Shot;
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

  return (
    <div className="border-t pt-3" aria-label="Shot versions">
      <h3 className="mb-2 text-sm font-medium">Shot versions</h3>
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
          No saved versions are available.
        </p>
      ) : (
        <div className="flex gap-3 overflow-x-auto pb-2">
          {versions.map((version, index) => {
            const canSelect = canSelectShotVersion(version, selecting !== null);
            return (
              <article
                key={version.id}
                className="bg-card w-44 shrink-0 space-y-2 rounded-xl border p-2"
              >
                <div className="bg-muted aspect-video overflow-hidden rounded-md">
                  {version.thumbnail_url ? (
                    // Signed thumbnails come from the authenticated versions endpoint.
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={version.thumbnail_url}
                      alt={`Preview of version ${versions.length - index}`}
                      className="size-full object-cover"
                    />
                  ) : (
                    <div className="text-muted-foreground flex size-full items-center justify-center text-xs">
                      Preview unavailable
                    </div>
                  )}
                </div>
                <p className="text-sm font-medium">
                  Version {versions.length - index}
                  {version.selected ? " · current" : ""}
                </p>
                <p className="text-muted-foreground text-xs">
                  {version.status}
                  {version.duration_seconds
                    ? ` · ${version.duration_seconds.toFixed(1)}s`
                    : ""}
                </p>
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
                      ? "Current"
                      : version.status !== "completed"
                        ? "Unavailable"
                        : "Use this version"}
                </Button>
              </article>
            );
          })}
        </div>
      )}
    </div>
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
