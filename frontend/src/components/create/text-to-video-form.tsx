"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { startPlanJob, type PlanInput } from "~/actions/director";
import { createProject } from "~/actions/projects";
import { Button } from "~/components/ui/button";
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

const RESUME_SCOPE = "text-to-video";

const DURATIONS = [15, 30, 45, 60, 90, 120, 180, 300, 600];
const QUALITY: DirectorPlanInput["quality_mode"][] = [
  "fast",
  "balanced",
  "best",
];

export function TextToVideoForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [prompt, setPrompt] = useState(searchParams.get("prompt") ?? "");
  const [duration, setDuration] = useState(30);
  const [aspectRatio, setAspectRatio] = useState("16:9");
  const [resolution, setResolution] = useState("720p");
  const [quality, setQuality] =
    useState<DirectorPlanInput["quality_mode"]>("balanced");
  const [style, setStyle] = useState("cinematic");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [pending, setPending] = useState<{
    projectId: string;
    planInput: DirectorPlanInput;
  } | null>(null);
  const [unconfirmed, setUnconfirmed] = useState<{
    projectInput: DirectorProjectInput;
    planInput: DirectorPlanInput;
    idempotencyKey: string;
  } | null>(null);
  const [resumeLoaded, setResumeLoaded] = useState(false);
  const submitLock = useRef(false);

  useEffect(() => {
    const saved = readDirectorResume(RESUME_SCOPE);
    if (saved) {
      const values = directorResumeFormValues(saved, "project");
      setPrompt(values.prompt);
      setDuration(values.duration);
      setAspectRatio(values.aspectRatio);
      setResolution(values.resolution);
      setQuality(values.quality);
      setStyle(values.style);
      if (saved.projectId) {
        setPending({ projectId: saved.projectId, planInput: saved.planInput });
      } else {
        setUnconfirmed({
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

  function planFromForm(): DirectorPlanInput {
    return {
      prompt: `${prompt.trim()}\n\nPlan this as a complete finished movie, not one long inference. Create a coherent sequence of editable scenes and shots with continuity across the story.`,
      project_type: "video",
      duration_seconds: duration,
      aspect_ratio: aspectRatio,
      resolution,
      quality_mode: quality,
      style: style.trim() || "cinematic",
    };
  }

  function projectFromBrief(input: DirectorPlanInput): DirectorProjectInput {
    return {
      title: prompt.trim().slice(0, 80),
      description: prompt.trim(),
      aspect_ratio: input.aspect_ratio,
      resolution: input.resolution,
    };
  }

  async function submit(
    existing?: { projectId: string; planInput: DirectorPlanInput },
    uncertain?: {
      projectInput: DirectorProjectInput;
      planInput: DirectorPlanInput;
      idempotencyKey: string;
    },
  ) {
    if (submitLock.current || submitting) return;
    if (!existing && !uncertain && !prompt.trim()) {
      setSubmitError("Write a brief for your movie first.");
      return;
    }
    submitLock.current = true;
    setSubmitting(true);
    setSubmitError(null);

    try {
      const planInput =
        existing?.planInput ?? uncertain?.planInput ?? planFromForm();
      const projectInput =
        uncertain?.projectInput ?? projectFromBrief(planInput);
      const idempotencyKey = existing
        ? ""
        : (uncertain?.idempotencyKey ??
          (await beginIdempotentAction("projects:create:text-to-video", {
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
          completeIdempotentAction(
            "projects:create:text-to-video",
            idempotencyKey,
          );
        setPending(null);
        setUnconfirmed(null);
        clearDirectorResume(RESUME_SCOPE);
        router.push(`/projects/${result.projectId}`);
      } else if (result.kind === "retry") {
        if (!existing)
          completeIdempotentAction(
            "projects:create:text-to-video",
            idempotencyKey,
          );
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
        setUnconfirmed(null);
        setSubmitError(result.message);
      } else {
        setUnconfirmed(result);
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
    !resumeLoaded || submitting || pending !== null || unconfirmed !== null;

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="space-y-5"
    >
      <fieldset
        disabled={fieldsDisabled}
        className="space-y-5 disabled:opacity-70"
      >
        <section className="border-border/80 bg-card rounded-2xl border p-4 shadow-sm sm:p-6">
          <div className="mb-4 flex items-start gap-3">
            <span className="bg-primary/10 text-primary flex size-10 shrink-0 items-center justify-center rounded-xl">
              ✦
            </span>
            <div>
              <h2 className="font-display text-lg font-semibold">
                Describe the movie you want
              </h2>
              <p className="text-muted-foreground mt-1 text-sm leading-relaxed">
                The Director turns your brief into a multi-scene storyboard.
                Nothing renders until you review and approve the editable plan.
              </p>
            </div>
          </div>
          <label htmlFor="text-to-video-prompt" className="sr-only">
            Movie brief
          </label>
          <Textarea
            id="text-to-video-prompt"
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            placeholder="A cinematic short film about a courier crossing a rain-soaked futuristic city to deliver a mysterious package. Start with a wide skyline, follow the courier through neon streets, build tension in a crowded market, and end at a quiet rooftop…"
            rows={5}
            maxLength={5000}
            required
            className="border-border/90 bg-background min-h-36 resize-y rounded-xl text-sm leading-relaxed"
          />
          <div className="text-muted-foreground mt-2 flex items-center justify-between text-[11px]">
            <span>Include subject, action, setting, tone and ending.</span>
            <span className="font-mono tabular-nums">
              {prompt.length.toLocaleString()} / 5,000
            </span>
          </div>
        </section>

        <section className="border-border/80 bg-card grid gap-4 rounded-2xl border p-4 shadow-sm sm:grid-cols-2 sm:p-5 xl:grid-cols-5">
          <label className="space-y-2 text-xs font-semibold">
            <span className="text-muted-foreground tracking-[0.12em] uppercase">
              Finished duration
            </span>
            <select
              value={duration}
              onChange={(event) => setDuration(Number(event.target.value))}
              className="border-border bg-background h-11 w-full rounded-xl border px-3 text-sm"
            >
              {!DURATIONS.includes(duration) && (
                <option value={duration}>{duration}s · saved request</option>
              )}
              {DURATIONS.map((value) => (
                <option key={value} value={value}>
                  {value >= 60
                    ? `${Math.floor(value / 60)}m${value % 60 ? ` ${value % 60}s` : ""}`
                    : `${value}s`}
                </option>
              ))}
            </select>
            <span className="text-muted-foreground block font-normal">
              The planner creates enough scenes for the full timeline.
            </span>
          </label>
          <label className="space-y-2 text-xs font-semibold">
            <span className="text-muted-foreground tracking-[0.12em] uppercase">
              Aspect ratio
            </span>
            <select
              value={aspectRatio}
              onChange={(event) => setAspectRatio(event.target.value)}
              className="border-border bg-background h-11 w-full rounded-xl border px-3 text-sm"
            >
              {!["16:9", "9:16", "1:1", "4:5"].includes(aspectRatio) && (
                <option value={aspectRatio}>
                  {aspectRatio} · saved request
                </option>
              )}
              <option value="16:9">16:9 · Landscape</option>
              <option value="9:16">9:16 · Vertical</option>
              <option value="1:1">1:1 · Square</option>
              <option value="4:5">4:5 · Portrait</option>
            </select>
          </label>
          <label className="space-y-2 text-xs font-semibold">
            <span className="text-muted-foreground tracking-[0.12em] uppercase">
              Resolution
            </span>
            <select
              value={resolution}
              onChange={(event) => setResolution(event.target.value)}
              className="border-border bg-background h-11 w-full rounded-xl border px-3 text-sm"
            >
              {!["420p", "720p"].includes(resolution) && (
                <option value={resolution}>{resolution} · saved request</option>
              )}
              <option value="420p">420p · Economy output</option>
              <option value="720p">720p · HD</option>
            </select>
          </label>
          <label className="space-y-2 text-xs font-semibold">
            <span className="text-muted-foreground tracking-[0.12em] uppercase">
              Visual style
            </span>
            <select
              value={style}
              onChange={(event) => setStyle(event.target.value)}
              className="border-border bg-background h-11 w-full rounded-xl border px-3 text-sm"
            >
              {![
                "cinematic",
                "creator",
                "corporate",
                "bold",
                "minimal",
              ].includes(style) && (
                <option value={style}>{style} · saved request</option>
              )}
              <option value="cinematic">Cinematic</option>
              <option value="creator">Creator / social</option>
              <option value="corporate">Corporate</option>
              <option value="bold">Bold / graphic</option>
              <option value="minimal">Minimal</option>
            </select>
          </label>
          <label className="space-y-2 text-xs font-semibold">
            <span className="text-muted-foreground tracking-[0.12em] uppercase">
              Planning quality
            </span>
            <select
              value={quality}
              onChange={(event) =>
                setQuality(
                  event.target.value as DirectorPlanInput["quality_mode"],
                )
              }
              className="border-border bg-background h-11 w-full rounded-xl border px-3 text-sm"
            >
              {QUALITY.map((value) => (
                <option key={value} value={value}>
                  {value === "best"
                    ? "High quality"
                    : value === "fast"
                      ? "Fast draft"
                      : "Balanced"}
                </option>
              ))}
            </select>
            <span className="text-muted-foreground block font-normal">
              This guides planning only; the production estimate appears before
              generation.
            </span>
          </label>
        </section>
      </fieldset>

      {submitError && (
        <div
          role="alert"
          className="border-destructive/30 bg-destructive/5 space-y-2 rounded-xl border p-3 text-sm"
        >
          <p>{submitError}</p>
          {pending ? (
            <Button asChild size="sm" variant="outline">
              <Link href={`/projects/${pending.projectId}`}>
                Open saved project
              </Link>
            </Button>
          ) : null}
          {unconfirmed ? (
            <Button asChild size="sm" variant="outline">
              <Link href="/projects">Check Projects</Link>
            </Button>
          ) : null}
        </div>
      )}

      <div className="border-border flex flex-col gap-3 border-t pt-4 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-muted-foreground max-w-lg text-xs leading-relaxed">
          {submitting
            ? "Saving your brief and starting the Director. Planning does not use generation credits."
            : pending
              ? "Your project is saved. Planning can be retried without creating another project."
              : "Review the editable plan and model-aware estimate before production generation starts."}
        </p>
        {pending ? (
          <Button
            type="button"
            onClick={() => void submit(pending)}
            disabled={submitting}
            className="bg-primary text-primary-foreground h-11 rounded-xl px-5 font-semibold"
          >
            {submitting ? "Retrying…" : "Retry planning"}
          </Button>
        ) : unconfirmed ? (
          <Button
            type="button"
            onClick={() => void submit(undefined, unconfirmed)}
            disabled={submitting}
            className="bg-primary text-primary-foreground h-11 rounded-xl px-5 font-semibold"
          >
            {submitting ? "Checking…" : "Retry safely"}
          </Button>
        ) : (
          <Button
            type="submit"
            disabled={submitting || !prompt.trim()}
            className="bg-primary text-primary-foreground hover:bg-primary/90 h-11 rounded-xl px-5 font-semibold shadow-[0_8px_20px_-12px_rgba(215,46,60,0.8)]"
          >
            {submitting ? "Starting…" : "Create editable storyboard"}
          </Button>
        )}
      </div>
    </form>
  );
}
