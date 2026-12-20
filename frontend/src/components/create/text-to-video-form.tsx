"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Clapperboard,
  Film,
  ImagePlus,
  Layers,
  Sparkles,
  Wand2,
} from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { startPlanJob, type PlanInput } from "~/actions/director";
import { createProject } from "~/actions/projects";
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
  const initialDuration = Number(searchParams.get("duration") ?? 0);
  const [prompt, setPrompt] = useState(searchParams.get("prompt") ?? "");
  const [duration, setDuration] = useState(
    DURATIONS.includes(initialDuration) ? initialDuration : 30,
  );
  const [aspectRatio, setAspectRatio] = useState(
    searchParams.get("aspect") ?? "16:9",
  );
  const [resolution, setResolution] = useState(
    searchParams.get("resolution") ?? "720p",
  );
  const [quality, setQuality] =
    useState<DirectorPlanInput["quality_mode"]>(
      (searchParams.get("quality") as DirectorPlanInput["quality_mode"]) ??
        "balanced",
    );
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
      className="contents"
    >
      <div className="studio-studio-grid">
        <fieldset disabled={fieldsDisabled} className="contents disabled:opacity-70">
          <div className="studio-studio-main">
            <section className="studio-card">
              <div className="studio-card-head">
                <h2 className="studio-card-title">
                  <Wand2 aria-hidden="true" className="size-[18px]" />
                  Script
                  <span className="studio-card-badge">brief</span>
                </h2>
                <div className="studio-inline-actions">
                  <button
                    type="button"
                    onClick={() => setPrompt("")}
                    className="studio-inline-btn is-danger"
                    disabled={!prompt}
                  >
                    Clear
                  </button>
                </div>
              </div>
              <div className="studio-field">
                <label htmlFor="text-to-video-prompt" className="sr-only">
                  Movie brief
                </label>
                <textarea
                  id="text-to-video-prompt"
                  value={prompt}
                  onChange={(event) => setPrompt(event.target.value)}
                  placeholder="A cinematic short film about a courier crossing a rain-soaked futuristic city to deliver a mysterious package. Start with a wide skyline, follow the courier through neon streets, build tension in a crowded market, and end at a quiet rooftop…"
                  rows={6}
                  maxLength={5000}
                  required
                />
                <div className="studio-field-meta">
                  <span>Include subject, action, setting, tone and ending</span>
                  <span>{prompt.length.toLocaleString()} / 5,000</span>
                </div>
              </div>
              <p className="studio-card-sub">
                The Director turns your brief into a multi-scene storyboard. Nothing
                renders until you review and approve the editable plan.
              </p>
            </section>

            <section className="studio-card is-tight">
              <div className="studio-card-head">
                <h2 className="studio-card-title">
                  <Sparkles aria-hidden="true" className="size-[18px]" />
                  Style presets
                </h2>
                <span className="studio-card-badge">{style}</span>
              </div>
              <div className="studio-preset-grid" role="group" aria-label="Visual style">
                {(
                  [
                    ["cinematic", "Cinematic"],
                    ["creator", "Creator"],
                    ["corporate", "Corporate"],
                    ["bold", "Bold"],
                    ["minimal", "Minimal"],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={style === value}
                    onClick={() => setStyle(value)}
                    className={`studio-preset${style === value ? " is-active" : ""}`}
                  >
                    <Film aria-hidden="true" className="size-5" />
                    <span className="studio-preset-label">{label}</span>
                    <span className="studio-preset-note">
                      {style === value ? "selected" : "preset"}
                    </span>
                  </button>
                ))}
              </div>
            </section>

            <section className="studio-card is-tight">
              <div className="studio-card-head">
                <h2 className="studio-card-title">
                  <Clapperboard aria-hidden="true" className="size-[18px]" />
                  Storyboard
                </h2>
                <span className="studio-card-badge">planned after review</span>
              </div>
              <div className="studio-storyboard-grid">
                <div className="studio-storyboard-tile" aria-disabled="true">
                  <Clapperboard aria-hidden="true" className="size-6" />
                  <span>Scene 1</span>
                  <span className="studio-preset-note">automatic</span>
                </div>
                <div className="studio-storyboard-tile" aria-disabled="true">
                  <Clapperboard aria-hidden="true" className="size-6" />
                  <span>Scene 2</span>
                  <span className="studio-preset-note">automatic</span>
                </div>
                <Link href="/projects" className="studio-storyboard-tile is-add">
                  <ImagePlus aria-hidden="true" className="size-6" />
                  <span>Saved plans</span>
                  <span className="studio-preset-note">projects</span>
                </Link>
              </div>
            </section>
          </div>

          <aside className="studio-studio-aside">
            <section className="studio-card is-tight">
              <div className="studio-card-head">
                <h2 className="studio-card-title">
                  <Layers aria-hidden="true" className="size-[18px]" />
                  Planner
                  <span className="studio-card-badge">director</span>
                </h2>
              </div>
              <div className="studio-model-row">
                <div className="studio-model-main">
                  <span className="studio-model-icon">
                    <Wand2 aria-hidden="true" className="size-5" />
                  </span>
                  <span>
                    <span className="studio-model-name">
                      Vivid Director
                      <span className="studio-model-pro">plan</span>
                    </span>
                    <span className="studio-model-note">
                      Multi-scene structure, narration and continuity.
                    </span>
                  </span>
                </div>
              </div>
              <div className="studio-field">
                <label htmlFor="ttv-duration" className="studio-param-label">
                  Finished duration
                </label>
                <select
                  id="ttv-duration"
                  value={duration}
                  onChange={(event) => setDuration(Number(event.target.value))}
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
                <span className="studio-field-note">
                  The planner creates enough scenes for the full timeline.
                </span>
              </div>
              <div>
                <span className="studio-param-label">Aspect ratio</span>
                <div className="studio-option-grid">
                  {["16:9", "9:16", "1:1", "4:5"].map((value) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={aspectRatio === value}
                      onClick={() => setAspectRatio(value)}
                      className={`studio-option${aspectRatio === value ? " is-active" : ""}`}
                    >
                      <span className="studio-option-label">
                        {value}
                        {aspectRatio === value ? <Sparkles aria-hidden="true" className="size-3.5" /> : null}
                      </span>
                      <span className="studio-option-note">
                        {value === "16:9"
                          ? "landscape"
                          : value === "9:16"
                            ? "vertical"
                            : value === "1:1"
                              ? "square"
                              : "portrait"}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            </section>

            <section className="studio-card is-tight">
              <div className="studio-card-head">
                <h2 className="studio-card-title">Output</h2>
                <span className="studio-card-badge">{resolution}</span>
              </div>
              <div>
                <span className="studio-param-label">Resolution</span>
                <div className="studio-option-grid">
                  {["420p", "720p"].map((value) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={resolution === value}
                      onClick={() => setResolution(value)}
                      className={`studio-option${resolution === value ? " is-active" : ""}`}
                    >
                      <span className="studio-option-label">{value}</span>
                      <span className="studio-option-note">
                        {value === "420p" ? "economy" : "hd"}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <span className="studio-param-label">Planning quality</span>
                <div className="studio-option-grid">
                  {QUALITY.map((value) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={quality === value}
                      onClick={() => setQuality(value)}
                      className={`studio-option${quality === value ? " is-active" : ""}`}
                    >
                      <span className="studio-option-label">
                        {value === "best"
                          ? "High quality"
                          : value === "fast"
                            ? "Fast draft"
                            : "Balanced"}
                      </span>
                      <span className="studio-option-note">{value}</span>
                    </button>
                  ))}
                </div>
                <span className="studio-field-note">
                  This guides planning only; the production estimate appears before
                  generation.
                </span>
              </div>
            </section>

            {submitError && (
              <div role="alert" className="studio-notice is-error">
                <p>{submitError}</p>
                {pending ? (
                  <Link
                    href={`/projects/${pending.projectId}`}
                    className="studio-inline-btn is-accent"
                  >
                    Open saved project
                  </Link>
                ) : null}
                {unconfirmed ? (
                  <Link href="/projects" className="studio-inline-btn is-accent">
                    Check Projects
                  </Link>
                ) : null}
              </div>
            )}

            <div className="studio-submit-row">
              <p className="studio-submit-note">
                {submitting
                  ? "Saving your brief and starting the Director. Planning does not use generation credits."
                  : pending
                    ? "Your project is saved. Planning can be retried without creating another project."
                    : "Review the editable plan and model-aware estimate before production generation starts."}
              </p>
              {pending ? (
                <button
                  type="button"
                  onClick={() => void submit(pending)}
                  disabled={submitting}
                  className="studio-generate-btn"
                >
                  {submitting ? "Retrying…" : "Retry planning"}
                </button>
              ) : unconfirmed ? (
                <button
                  type="button"
                  onClick={() => void submit(undefined, unconfirmed)}
                  disabled={submitting}
                  className="studio-generate-btn"
                >
                  {submitting ? "Checking…" : "Retry safely"}
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={submitting || !prompt.trim()}
                  className="studio-generate-btn"
                >
                  <Sparkles aria-hidden="true" className="size-[18px]" />
                  {submitting ? "Starting…" : "Generate"}
                </button>
              )}
            </div>
          </aside>
        </fieldset>
      </div>
    </form>
  );
}
