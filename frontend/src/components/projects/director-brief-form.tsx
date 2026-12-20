"use client";
/**
 * Director brief for a project that has no plan yet — the approved
 * `project_storyboard_empty_ai_director_brief_state` frame: a brief textarea
 * with the frame's mono parameter groups and a primary plan action.
 *
 * This is real functionality: it starts the existing planning job
 * (POST /projects/{id}/plan-jobs) for this project. Planning does not reserve
 * or spend generation credits; the production quote gate remains intact.
 */
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Clapperboard, Sparkles, Wand2 } from "lucide-react";
import { startPlanJob, type PlanInput } from "~/actions/director";

const DURATIONS = [15, 30, 45, 60, 90, 120, 180, 300, 600];
const ASPECTS = ["16:9", "9:16", "1:1", "4:5"];
const RESOLUTIONS = ["420p", "720p"];
const QUALITIES: NonNullable<PlanInput["quality_mode"]>[] = ["fast", "balanced", "best"];

export function DirectorBriefForm({
  projectId,
  initialPrompt = "",
  aspectRatio = "16:9",
  resolution = "720p",
}: {
  projectId: string;
  initialPrompt?: string;
  aspectRatio?: string;
  resolution?: string;
}) {
  const router = useRouter();
  const [prompt, setPrompt] = useState(initialPrompt);
  const [duration, setDuration] = useState(30);
  const [aspect, setAspect] = useState(aspectRatio);
  const [outputResolution, setOutputResolution] = useState(resolution);
  const [quality, setQuality] = useState<NonNullable<PlanInput["quality_mode"]>>("balanced");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    if (!prompt.trim() || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const result = await startPlanJob(projectId, {
        prompt: `${prompt.trim()}\n\nPlan this as a complete finished movie with a coherent sequence of editable scenes and shots.`,
        project_type: "video",
        duration_seconds: duration,
        aspect_ratio: aspect,
        resolution: outputResolution,
        quality_mode: quality,
        style: "cinematic",
      });
      if (result.ok) {
        router.refresh();
      } else {
        setError(result.message);
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form
      className="studio-card"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <div className="studio-card-head">
        <h2 className="studio-card-title">
          <Wand2 aria-hidden="true" className="size-[18px]" />
          Director brief
          <span className="studio-card-badge">no plan yet</span>
        </h2>
        <span className="studio-card-badge">planning is free</span>
      </div>
      <p className="studio-card-sub">
        Describe the movie. The Director plans scenes, shots and narration for you
        to review and edit before anything is rendered.
      </p>
      <div className="studio-field">
        <label htmlFor="director-brief" className="sr-only">
          Director brief
        </label>
        <textarea
          id="director-brief"
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          placeholder="A cinematic short about a courier crossing a rain-soaked city at night…"
          rows={6}
          maxLength={5000}
          disabled={submitting}
        />
        <div className="studio-field-meta">
          <span>Include subject, action, setting, tone and ending</span>
          <span>{prompt.length.toLocaleString()} / 5,000</span>
        </div>
      </div>

      <div className="studio-param-grid">
        <div className="studio-param-group">
          <label htmlFor="brief-duration" className="studio-param-label">
            Duration
          </label>
          <select
            id="brief-duration"
            value={duration}
            disabled={submitting}
            onChange={(event) => setDuration(Number(event.target.value))}
            className="studio-param-select"
          >
            {DURATIONS.map((value) => (
              <option key={value} value={value}>
                {value}s
              </option>
            ))}
          </select>
        </div>
        <div className="studio-param-group">
          <span className="studio-param-label">Aspect</span>
          <div className="studio-param-chips">
            {ASPECTS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={aspect === value}
                disabled={submitting}
                onClick={() => setAspect(value)}
                className={`studio-param-chip${aspect === value ? " is-active" : ""}`}
              >
                {value}
              </button>
            ))}
          </div>
        </div>
        <div className="studio-param-group">
          <span className="studio-param-label">Resolution</span>
          <div className="studio-param-chips">
            {RESOLUTIONS.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={outputResolution === value}
                disabled={submitting}
                onClick={() => setOutputResolution(value)}
                className={`studio-param-chip${outputResolution === value ? " is-active" : ""}`}
              >
                {value}
              </button>
            ))}
          </div>
        </div>
        <div className="studio-param-group">
          <span className="studio-param-label">Plan quality</span>
          <div className="studio-param-chips">
            {QUALITIES.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={quality === value}
                disabled={submitting}
                onClick={() => setQuality(value)}
                className={`studio-param-chip${quality === value ? " is-active" : ""}`}
              >
                {value}
              </button>
            ))}
          </div>
        </div>
      </div>

      {error && (
        <div role="alert" className="studio-notice is-error">
          {error}
        </div>
      )}

      <div className="studio-prompt-actions">
        <span className="studio-cost-note">
          <Clapperboard aria-hidden="true" className="mr-1 inline size-3.5" />
          Planning creates an editable storyboard; rendering needs an approved quote.
        </span>
        <button type="submit" disabled={submitting || !prompt.trim()} className="studio-generate-btn">
          <Sparkles aria-hidden="true" className="size-[18px]" />
          {submitting ? "Starting…" : "Plan storyboard"}
        </button>
      </div>
    </form>
  );
}
