"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { createProject } from "~/actions/projects";
import { startPlanJob, type PlanInput } from "~/actions/director";
import type { CatalogModel } from "~/actions/models";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Textarea } from "~/components/ui/textarea";
import {
  beginIdempotentAction,
  completeIdempotentAction,
} from "~/lib/idempotency-key";
import {
  submitDirectorPlan,
  type DirectorPlanInput,
  type DirectorProjectInput,
} from "~/lib/director-submission";
import {
  clearDirectorResume,
  directorResumeFormValues,
  readDirectorResume,
  saveDirectorResume,
} from "~/lib/director-resume";

const RESUME_SCOPE = "director-prompt";

const PLATFORMS = [
  ["none", "No specific platform"],
  ["instagram_reels", "Instagram Reels"],
  ["tiktok", "TikTok"],
  ["youtube", "YouTube"],
  ["youtube_shorts", "YouTube Shorts"],
] as const;
const RATIOS = [
  ["16:9", "16:9 · Landscape"],
  ["9:16", "9:16 · Vertical"],
  ["1:1", "1:1 · Square"],
  ["4:5", "4:5 · Portrait"],
] as const;
const QUALITY = [
  ["fast", "Fast draft", "Quick planning profile"],
  ["balanced", "Balanced", "Recommended starting point"],
  ["best", "High quality", "Higher quality plan settings"],
] as const;

function Field({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="space-y-1.5 text-xs font-semibold">
      <span className="text-muted-foreground tracking-[0.12em] uppercase">
        {label}
      </span>
      {children}
    </label>
  );
}

export function DirectorPromptForm({
  initialPrompt = "",
  models = [],
}: {
  initialPrompt?: string;
  models?: CatalogModel[];
}) {
  const router = useRouter();
  const [prompt, setPrompt] = useState(initialPrompt);
  const [duration, setDuration] = useState(30);
  const [platform, setPlatform] = useState("none");
  const [style, setStyle] = useState("cinematic");
  const [aspectRatio, setAspectRatio] = useState("16:9");
  const [resolution, setResolution] = useState("720p");
  const [quality, setQuality] =
    useState<DirectorPlanInput["quality_mode"]>("balanced");
  const [modelId, setModelId] = useState("auto");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [pending, setPending] = useState<{
    projectId: string;
    planInput: DirectorPlanInput;
  } | null>(null);
  const [pendingCreate, setPendingCreate] = useState<{
    projectInput: DirectorProjectInput;
    planInput: DirectorPlanInput;
    idempotencyKey: string;
  } | null>(null);
  const [resumeLoaded, setResumeLoaded] = useState(false);
  const submitLock = useRef(false);
  const selected = useMemo(
    () => models.find((model) => model.id === modelId),
    [models, modelId],
  );

  useEffect(() => {
    const saved = readDirectorResume(RESUME_SCOPE);
    if (saved) {
      const values = directorResumeFormValues(saved, "plan");
      setPrompt(values.prompt);
      setDuration(values.duration);
      setPlatform(values.platform);
      setStyle(values.style);
      setAspectRatio(values.aspectRatio);
      setResolution(values.resolution);
      setQuality(values.quality);
      setModelId(values.modelId);
      if (saved.projectId) {
        setPending({ projectId: saved.projectId, planInput: saved.planInput });
      } else {
        setPendingCreate({
          projectInput: saved.projectInput,
          planInput: saved.planInput,
          idempotencyKey: saved.idempotencyKey,
        });
      }
      setSubmitError(
        "A previous Director request needs confirmation. Resume it to avoid creating duplicate work.",
      );
    }
    setResumeLoaded(true);
  }, []);

  function planInputFromForm(): DirectorPlanInput {
    return {
      prompt: prompt.trim(),
      duration_seconds: duration,
      aspect_ratio: aspectRatio,
      resolution,
      quality_mode: quality,
      model_id: modelId === "auto" ? undefined : modelId,
      target_platform: platform === "none" ? undefined : platform,
      style: style.trim() || "cinematic",
    };
  }

  function projectInputFromForm(
    input: DirectorPlanInput,
  ): DirectorProjectInput {
    return {
      title: input.prompt.slice(0, 80),
      description: input.prompt,
      aspect_ratio: input.aspect_ratio,
      resolution: input.resolution,
    };
  }

  async function submit(
    existing?: { projectId: string; planInput: DirectorPlanInput },
    unconfirmed?: {
      projectInput: DirectorProjectInput;
      planInput: DirectorPlanInput;
      idempotencyKey: string;
    },
  ) {
    if (submitLock.current || submitting) return;
    if (!existing && !unconfirmed && !prompt.trim()) {
      setSubmitError("Describe what you want to create first.");
      return;
    }
    submitLock.current = true;
    setSubmitting(true);
    setSubmitError(null);

    try {
      const planInput =
        existing?.planInput ?? unconfirmed?.planInput ?? planInputFromForm();
      const projectInput =
        unconfirmed?.projectInput ?? projectInputFromForm(planInput);
      const idempotencyKey = existing
        ? ""
        : (unconfirmed?.idempotencyKey ??
          (await beginIdempotentAction("projects:create:director", {
            projectInput,
            planInput,
          })));
      if (!existing) {
        saveDirectorResume(RESUME_SCOPE, {
          projectInput,
          planInput,
          idempotencyKey,
        });
      }
      const result = await submitDirectorPlan({
        projectId: existing?.projectId,
        idempotencyKey,
        projectInput,
        planInput,
        createProject: async (input, key) => {
          const project = await createProject({
            ...input,
            idempotencyKey: key,
          });
          saveDirectorResume(RESUME_SCOPE, {
            projectInput,
            planInput,
            idempotencyKey,
            projectId: project.id,
          });
          return project;
        },
        startPlan: (projectId, input) =>
          startPlanJob(projectId, input as PlanInput),
      });

      if (result.kind === "started") {
        if (!existing)
          completeIdempotentAction("projects:create:director", idempotencyKey);
        setPending(null);
        setPendingCreate(null);
        clearDirectorResume(RESUME_SCOPE);
        router.push(`/projects/${result.projectId}`);
      } else if (result.kind === "retry") {
        if (!existing)
          completeIdempotentAction("projects:create:director", idempotencyKey);
        setPending({
          projectId: result.projectId,
          planInput: result.planInput,
        });
        saveDirectorResume(RESUME_SCOPE, {
          projectInput,
          planInput: result.planInput,
          idempotencyKey,
          projectId: result.projectId,
        });
        setPendingCreate(null);
        setSubmitError(result.message);
      } else {
        setPendingCreate(result);
        saveDirectorResume(RESUME_SCOPE, {
          projectInput: result.projectInput,
          planInput: result.planInput,
          idempotencyKey: result.idempotencyKey,
        });
        setSubmitError(result.message);
      }
    } finally {
      submitLock.current = false;
      setSubmitting(false);
    }
  }

  const fieldsDisabled =
    !resumeLoaded || submitting || pending !== null || pendingCreate !== null;

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="neo-panel space-y-5 p-5"
    >
      <fieldset
        disabled={fieldsDisabled}
        className="space-y-5 disabled:opacity-70"
      >
        <label
          htmlFor="director-prompt"
          className="block space-y-2 text-xs font-semibold"
        >
          <span className="text-muted-foreground tracking-[0.12em] uppercase">
            Your brief
          </span>
          <Textarea
            id="director-prompt"
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            placeholder="Describe the story, subject, setting and ending…"
            rows={4}
            minLength={1}
            maxLength={5000}
            required
            className="border-0 bg-transparent p-0 text-base shadow-none focus-visible:ring-0"
          />
          <span className="text-muted-foreground block text-right font-normal">
            {prompt.length.toLocaleString()} / 5,000 characters
          </span>
        </label>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Finished duration">
            <select
              value={duration}
              onChange={(event) => setDuration(Number(event.target.value))}
              className="studio-select"
            >
              {![15, 30, 45, 60, 90, 120].includes(duration) && (
                <option value={duration}>{duration}s · saved request</option>
              )}
              {[15, 30, 45, 60, 90, 120].map((value) => (
                <option key={value} value={value}>
                  {value}s finished video
                </option>
              ))}
            </select>
          </Field>
          <Field label="Platform">
            <select
              value={platform}
              onChange={(event) => setPlatform(event.target.value)}
              className="studio-select"
            >
              {!PLATFORMS.some(([value]) => value === platform) && (
                <option value={platform}>{platform} · saved request</option>
              )}
              {PLATFORMS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Aspect ratio">
            <select
              value={aspectRatio}
              onChange={(event) => setAspectRatio(event.target.value)}
              className="studio-select"
            >
              {!RATIOS.some(([value]) => value === aspectRatio) && (
                <option value={aspectRatio}>
                  {aspectRatio} · saved request
                </option>
              )}
              {RATIOS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Resolution">
            <select
              value={resolution}
              onChange={(event) => setResolution(event.target.value)}
              className="studio-select"
            >
              {!["420p", "720p", "1080p"].includes(resolution) && (
                <option value={resolution}>{resolution} · saved request</option>
              )}
              <option value="420p">420p · Economy</option>
              <option value="720p">720p · HD</option>
              <option value="1080p">1080p · Pro</option>
            </select>
          </Field>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Visual style">
            <Input
              value={style}
              onChange={(event) => setStyle(event.target.value)}
              placeholder="cinematic, creator, corporate…"
              className="h-10 rounded-xl"
            />
          </Field>
          <Field label="Model engine">
            <select
              value={modelId}
              onChange={(event) => setModelId(event.target.value)}
              className="studio-select"
            >
              {!models.some((model) => model.id === modelId) &&
                modelId !== "auto" && (
                  <option value={modelId}>{modelId} · saved request</option>
                )}
              <option value="auto">Auto · best fit for this brief</option>
              {models.map((model) => (
                <option key={model.id} value={model.id}>
                  {model.name} · {model.quality_tier ?? "standard"}
                </option>
              ))}
            </select>
          </Field>
        </div>

        <div
          className="grid grid-cols-1 gap-2 sm:grid-cols-3"
          role="group"
          aria-label="Planning quality"
        >
          {QUALITY.map(([value, label, hint]) => (
            <button
              key={value}
              type="button"
              aria-pressed={quality === value}
              onClick={() => setQuality(value)}
              className={`rounded-xl border px-3 py-2.5 text-left transition ${quality === value ? "border-primary bg-primary/[0.08] shadow-[inset_0_0_0_1px_rgba(215,46,60,0.16)]" : "border-border hover:border-primary/40"}`}
            >
              <span className="block text-sm font-semibold">{label}</span>
              <span className="text-muted-foreground mt-0.5 block text-xs">
                {hint}
              </span>
            </button>
          ))}
        </div>

        {selected && (
          <div className="border-border/80 bg-muted/30 text-muted-foreground rounded-xl border px-3 py-2 text-xs">
            <strong className="text-foreground">{selected.name}</strong> ·{" "}
            {selected.capabilities.duration_options?.length
              ? `${selected.capabilities.duration_options.join(", ")}s shots`
              : "provider-native duration"}{" "}
            · {selected.credits_per_unit} credits/{selected.unit}
          </div>
        )}
      </fieldset>

      {submitError && (
        <div
          role="alert"
          className="border-destructive/30 bg-destructive/5 space-y-2 rounded-xl border p-3 text-sm"
        >
          <p>{submitError}</p>
          {pending ? (
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                onClick={() => void submit(pending)}
                disabled={submitting}
              >
                {submitting ? "Retrying…" : "Retry planning"}
              </Button>
              <Button asChild type="button" size="sm" variant="outline">
                <Link href={`/projects/${pending.projectId}`}>
                  Open saved project
                </Link>
              </Button>
            </div>
          ) : pendingCreate ? (
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                onClick={() => void submit(undefined, pendingCreate)}
                disabled={submitting}
              >
                {submitting ? "Checking…" : "Retry safely"}
              </Button>
              <Button asChild type="button" size="sm" variant="outline">
                <Link href="/projects">Check Projects</Link>
              </Button>
            </div>
          ) : (
            <Button asChild type="button" size="sm" variant="outline">
              <Link href="/projects">Check Projects</Link>
            </Button>
          )}
        </div>
      )}

      <div className="border-border flex flex-col gap-3 border-t pt-4 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-muted-foreground text-xs">
          {submitting
            ? "Saving your brief and starting the Director. Planning does not use generation credits."
            : pending
              ? "Your project is saved. Retry uses that project and the same brief."
              : "Planning is free. Review the storyboard and model-aware estimate before any generation starts."}
        </p>
        {pending ? (
          <Button
            type="button"
            onClick={() => void submit(pending)}
            disabled={submitting}
            className="surface-gold"
          >
            {submitting ? "Starting…" : "Retry planning"}
          </Button>
        ) : pendingCreate ? (
          <Button
            type="button"
            onClick={() => void submit(undefined, pendingCreate)}
            disabled={submitting}
            className="surface-gold"
          >
            {submitting ? "Checking…" : "Retry safely"}
          </Button>
        ) : (
          <Button
            type="submit"
            disabled={submitting || !prompt.trim()}
            className="surface-gold"
          >
            {submitting ? "Starting…" : "Plan my video"}
          </Button>
        )}
      </div>
    </form>
  );
}
