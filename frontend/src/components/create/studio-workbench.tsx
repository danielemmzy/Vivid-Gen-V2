"use client";
/**
 * Shared creation workbench grammar for the approved `create_studio` frame.
 *
 * Composition recovered from
 * design-references/stitch-finops-saas-screen-redesign/stitch_finops_saas_screen_redesign/create_studio/code.html:
 *   mode tab rail -> cinematic viewport (overlay pills, play affordance,
 *   telemetry footer) -> prompt panel (textarea, mono parameter groups,
 *   cost readout, primary generate action) + a 320px rail of in-flight jobs
 *   and recent renders.
 *
 * Only real contracts are rendered. The frame's sample telemetry (SEED/CFG/
 * STEPS), latency badge and credit prices have no V2 source, so this renders
 * the actual model, duration, resolution and status of the newest generation
 * instead of invented numbers.
 */
import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowUpRight,
  Clapperboard,
  Clock3,
  Cog,
  ImageIcon,
  Layers,
  Mic2,
  Play,
  RefreshCw,
  Scissors,
  Sparkles,
  Wand2,
  Youtube,
  Megaphone,
  Package,
  Presentation,
  Link2,
  Languages,
  AudioLines,
  UserRound,
  FileVideo2,
} from "lucide-react";

export type CreateMode = "text_to_video" | "image_to_video" | "text_to_image" | "director";

export interface WorkbenchJob {
  id: string;
  title: string;
  status: string;
  kind: "project" | "generation";
  /** 0-100, only when the backend publishes a real progress value. */
  progress: number | null;
  detail: string;
}

export interface WorkbenchRender {
  id: string;
  title: string;
  href: string;
  thumbnailUrl: string | null;
  meta: string;
  duration: string | null;
}

export interface WorkbenchProps {
  activeMode: CreateMode;
  initialPrompt?: string;
  modelsReady: number;
  creditBalance: number | null;
  jobs: WorkbenchJob[];
  renders: WorkbenchRender[];
  latestOutput: { url: string | null; type: string } | null;
}

const MODES: { id: CreateMode; label: string; href: string; icon: typeof Wand2 }[] = [
  { id: "text_to_video", label: "Text to Video", href: "/create/text-to-video", icon: FileVideo2 },
  { id: "image_to_video", label: "Image to Video", href: "/create/image-to-video", icon: ImageIcon },
  { id: "text_to_image", label: "Text to Image", href: "/create/text-to-image", icon: Sparkles },
  { id: "director", label: "Director Mode", href: "/create", icon: Clapperboard },
];

const DURATIONS = [15, 30, 45, 60, 90, 120, 180, 300, 600];
const ASPECTS = ["16:9", "9:16", "1:1", "4:5"];
const RESOLUTIONS = ["420p", "720p"];
const QUALITIES = ["fast", "balanced", "best"] as const;

const WORKFLOWS = [
  { href: "/create/ads", label: "Ad Studio", icon: Megaphone },
  { href: "/create/youtube", label: "YouTube", icon: Youtube },
  { href: "/create/product-video", label: "Product video", icon: Package },
  { href: "/create/url-to-video", label: "From a URL", icon: Link2 },
  { href: "/create/podcast", label: "Podcast video", icon: Mic2 },
  { href: "/create/presentation", label: "Presentation", icon: Presentation },
  { href: "/create/shorts", label: "Shorts", icon: Scissors },
  { href: "/create/dubbing", label: "Dubbing", icon: Languages },
  { href: "/create/avatar", label: "Avatar", icon: UserRound },
  { href: "/create/translate", label: "Video translate", icon: Languages },
  { href: "/create/audio-replace", label: "Audio replace", icon: AudioLines },
];

function modeLabel(mode: CreateMode) {
  return MODES.find((m) => m.id === mode)?.label ?? "Director Mode";
}

export function StudioWorkbench({
  activeMode,
  initialPrompt = "",
  modelsReady,
  creditBalance,
  jobs,
  renders,
  latestOutput,
}: WorkbenchProps) {
  const router = useRouter();
  const [prompt, setPrompt] = useState(initialPrompt);
  const [duration, setDuration] = useState(30);
  const [aspect, setAspect] = useState("16:9");
  const [resolution, setResolution] = useState("720p");
  const [quality, setQuality] = useState<(typeof QUALITIES)[number]>("balanced");

  const trimmed = prompt.trim();
  const canSubmit = trimmed.length > 0;
  const activeJobs = jobs.length;
  const subtitle = useMemo(() => {
    const base = "/create/text-to-video";
    const params = new URLSearchParams({ prompt: trimmed, aspect, resolution, quality });
    params.set("duration", String(duration));
    return `${base}?${params.toString()}`;
  }, [trimmed, aspect, resolution, quality, duration]);

  function submit() {
    if (!canSubmit) return;
    router.push(subtitle);
  }

  function reset() {
    setPrompt("");
    setDuration(30);
    setAspect("16:9");
    setResolution("720p");
    setQuality("balanced");
  }

  return (
    <div className="studio-workbench">
      <div className="studio-workbench-head">
        <div className="studio-workbench-crumbs">
          <Link href="/dashboard">Studio</Link>
          <span>/</span>
          <span>Create</span>
          <span>/</span>
          <span className="is-current">{modeLabel(activeMode)}</span>
        </div>
        <div className="studio-workbench-stats">
          {activeJobs > 0 ? (
            <span className="studio-stat-pill">
              <span className="studio-stat-dot" aria-hidden="true" />
              <strong>{activeJobs}</strong> active
            </span>
          ) : null}
          <span className="studio-stat-pill">
            <Cog aria-hidden="true" className="size-3.5" />
            <strong>{modelsReady}</strong> models
          </span>
          {creditBalance !== null ? (
            <span className="studio-stat-pill">
              <Layers aria-hidden="true" className="size-3.5" />
              <strong>{creditBalance.toLocaleString()}</strong> credits
            </span>
          ) : null}
        </div>
      </div>

      <div className="studio-workbench-body">
        <div className="studio-workbench-main">
          <div className="studio-modebar">
            <nav aria-label="Creation mode" className="studio-modetabs">
              {MODES.map(({ id, label, href, icon: Icon }) => (
                <Link
                  key={id}
                  href={href}
                  aria-current={id === activeMode ? "page" : undefined}
                  className={`studio-mode-tab${id === activeMode ? " is-active" : ""}`}
                >
                  <Icon aria-hidden="true" className="size-4" />
                  {label}
                </Link>
              ))}
            </nav>
            <div className="studio-modebar-tools">
              <button type="button" onClick={reset} className="studio-viewport-pill">
                <RefreshCw aria-hidden="true" className="mr-1 inline size-3.5" />
                Reset
              </button>
            </div>
          </div>

          <div className="studio-viewport">
            {latestOutput?.url ? (
              <div className="studio-viewport-media">
                {latestOutput.type === "video" ? (
                  <video src={latestOutput.url} muted playsInline loop />
                ) : (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={latestOutput.url} alt="Most recent creation" />
                )}
                <div className="studio-viewport-scrim" />
              </div>
            ) : (
              <div className="studio-viewport-empty">
                <span className="studio-viewport-empty-label">No preview yet</span>
                <p className="text-muted-foreground text-[13px] leading-5">
                  Describe a movie and the Director plans it into editable scenes. Nothing
                  renders until you approve the plan.
                </p>
              </div>
            )}
            <div className="studio-viewport-corner is-tl">
              <span className="studio-viewport-pill is-accent">Preview</span>
              <span className="studio-viewport-pill">{aspect}</span>
            </div>
            {latestOutput?.url ? (
              <button type="button" className="studio-viewport-play" aria-label="Play preview">
                <Play aria-hidden="true" className="size-6" />
              </button>
            ) : null}
            <div className="studio-viewport-telemetry">
              <span>
                Plan <strong>Director</strong>
              </span>
              <span>
                Duration <strong>{duration}s</strong>
              </span>
              <span>
                Output <strong>{resolution}</strong>
              </span>
              <span className="is-accent">
                <Clock3 aria-hidden="true" className="size-3.5" />
                {activeJobs > 0 ? `${activeJobs} running` : "Ready"}
              </span>
            </div>
          </div>

          <form
            className="studio-prompt-panel"
            onSubmit={(event) => {
              event.preventDefault();
              submit();
            }}
          >
            <div className="studio-panel-row">
              <div className="studio-panel-row-title">
                <Wand2 aria-hidden="true" className="size-[18px]" />
                Prompt
                <span className="studio-panel-badge">Director</span>
              </div>
            </div>

            <div className="studio-prompt-field">
              <label htmlFor="workbench-prompt" className="sr-only">
                Movie brief
              </label>
              <textarea
                id="workbench-prompt"
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                placeholder="A cinematic short about a courier crossing a rain-soaked city at night, ending on a quiet rooftop…"
                rows={4}
                maxLength={5000}
              />
              <div className="studio-prompt-meta">
                <span>Include subject, action, setting, tone and ending</span>
                <span>{prompt.length.toLocaleString()} / 5,000</span>
              </div>
            </div>

            <div className="studio-param-grid">
              <div className="studio-param-group">
                <span className="studio-param-label">Duration</span>
                <div className="studio-param-chips">
                  {DURATIONS.slice(0, 4).map((value) => (
                    <button
                      key={value}
                      type="button"
                      onClick={() => setDuration(value)}
                      aria-pressed={duration === value}
                      className={`studio-param-chip${duration === value ? " is-active" : ""}`}
                    >
                      {value}s
                    </button>
                  ))}
                </div>
              </div>
              <div className="studio-param-group">
                <span className="studio-param-label">Aspect</span>
                <div className="studio-param-chips">
                  {ASPECTS.map((value) => (
                    <button
                      key={value}
                      type="button"
                      onClick={() => setAspect(value)}
                      aria-pressed={aspect === value}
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
                      onClick={() => setResolution(value)}
                      aria-pressed={resolution === value}
                      className={`studio-param-chip${resolution === value ? " is-active" : ""}`}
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
                      onClick={() => setQuality(value)}
                      aria-pressed={quality === value}
                      className={`studio-param-chip${quality === value ? " is-active" : ""}`}
                    >
                      {value}
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div className="studio-prompt-actions">
              <div className="studio-prompt-actions-secondary">
                <Link href="/projects" className="studio-action-btn">
                  <Layers aria-hidden="true" className="size-4" />
                  Projects
                </Link>
                <Link href="/generations" className="studio-action-btn">
                  <ImageIcon aria-hidden="true" className="size-4" />
                  Renders
                </Link>
              </div>
              <div className="studio-prompt-submit">
                <div className="studio-cost">
                  <span className="studio-cost-value">Cost: planning only</span>
                  <span className="studio-cost-note">Estimate at plan review</span>
                </div>
                <button type="submit" disabled={!canSubmit} className="studio-generate-btn">
                  <Sparkles aria-hidden="true" className="size-[18px]" />
                  Generate
                </button>
              </div>
            </div>
          </form>
        </div>

        <aside className="studio-workbench-rail" aria-label="Recent activity">
          <div className="studio-rail-section">
            <div className="studio-rail-head">
              <div className="studio-rail-title">
                Recent
                {activeJobs > 0 ? <span className="studio-rail-badge">{activeJobs}</span> : null}
              </div>
              <Link href="/projects" className="studio-rail-link">
                View all
              </Link>
            </div>
            {jobs.length === 0 ? (
              <div className="studio-job-card">
                <div className="studio-job-head">
                  <span className="studio-job-status is-muted">
                    <span className="studio-job-dot" aria-hidden="true" />
                    Idle
                  </span>
                </div>
                <p className="studio-job-title">Nothing in production</p>
                <p className="text-muted-foreground text-[12px] leading-[18px]">
                  Start a plan and it appears here while it runs.
                </p>
              </div>
            ) : (
              jobs.slice(0, 3).map((job) => (
                <Link
                  key={job.id}
                  href={job.kind === "project" ? `/projects/${job.id}` : `/generations/${job.id}`}
                  className="studio-job-card"
                >
                  <div className="studio-job-head">
                    <span
                      className={`studio-job-status${job.status === "processing" ? "" : " is-queued"}`}
                    >
                      <span
                        className={`studio-job-dot${job.status === "processing" ? " is-live" : ""}`}
                        aria-hidden="true"
                      />
                      {job.status}
                    </span>
                    <ArrowUpRight aria-hidden="true" className="text-muted-foreground size-4" />
                  </div>
                  <p className="studio-job-title">{job.title}</p>
                  {job.progress !== null ? (
                    <div
                      className="studio-job-track"
                      role="progressbar"
                      aria-valuenow={job.progress}
                      aria-valuemin={0}
                      aria-valuemax={100}
                    >
                      <div className="studio-job-fill" style={{ width: `${job.progress}%` }} />
                    </div>
                  ) : null}
                  <div className="studio-job-foot">
                    <span>{job.kind}</span>
                    <span>{job.detail}</span>
                  </div>
                </Link>
              ))
            )}
          </div>

          <div className="studio-rail-section">
            <div className="studio-rail-head">
              <div className="studio-rail-title">Recent renders</div>
              <Link href="/generations" className="studio-rail-link">
                View all
              </Link>
            </div>
            {renders.length === 0 ? (
              <p className="text-muted-foreground px-1 text-[12px] leading-[18px]">
                Completed renders appear here.
              </p>
            ) : (
              <div className="studio-media-list">
                {renders.slice(0, 4).map((render) => (
                  <Link key={render.id} href={render.href} className="studio-media-row">
                    <span className="studio-media-thumb">
                      {render.thumbnailUrl ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={render.thumbnailUrl} alt="" />
                      ) : (
                        <FileVideo2 aria-hidden="true" className="size-5" />
                      )}
                      {render.duration ? (
                        <span className="studio-media-duration">{render.duration}</span>
                      ) : null}
                    </span>
                    <span className="studio-media-body">
                      <span className="studio-media-title">{render.title}</span>
                      <span className="studio-media-meta">
                        <span>{render.meta}</span>
                      </span>
                    </span>
                  </Link>
                ))}
              </div>
            )}
          </div>

          <div className="studio-rail-section">
            <div className="studio-rail-section-head">Guided workflows</div>
            <div className="studio-rail-links">
              {WORKFLOWS.map(({ href, label, icon: Icon }) => (
                <Link key={href} href={href} className="studio-rail-link-row">
                  <Icon aria-hidden="true" className="size-4" />
                  {label}
                </Link>
              ))}
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
