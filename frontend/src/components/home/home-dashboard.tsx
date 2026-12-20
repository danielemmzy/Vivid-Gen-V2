import { formatDistanceToNow } from "date-fns/formatDistanceToNow";
import {
  ArrowRight,
  ArrowUpRight,
  AudioLines,
  Coins,
  ImageIcon,
  Play,
  Sparkles,
  WandSparkles,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import type { CreditBalance, CreditTransaction } from "~/actions/credits";
import type { GenerationResult } from "~/actions/generation";
import type { Project } from "~/actions/projects";
import {
  GenerationStatusBadge,
  isInFlight,
} from "~/components/generation-status-badge";
import { HomePromptBar } from "~/components/home/prompt-bar";
import { DashboardRefreshButton } from "~/components/home/dashboard-refresh-button";
import {
  formatDashboardCount,
  formatElapsed,
  hasDashboardUnavailableData,
  isActiveProject,
} from "~/components/home/dashboard-data";
import { LottieMark } from "~/components/lottie-mark";
import { VerificationNotice } from "~/components/account/verification-notice";
import { ProjectStatusBadge } from "~/components/projects/status-badges";
import { getProjectSummary } from "~/components/projects/projects-library-model";
import { TYPE_LABELS } from "~/lib/generation-types";

const quickStarts: {
  href: string;
  label: string;
  hint: string;
  icon: LucideIcon;
  meta: string;
}[] = [
  {
    href: "/create",
    label: "AI Director",
    hint: "Turn a brief into a complete scene plan, then approve the production.",
    icon: WandSparkles,
    meta: "Recommended",
  },
  {
    href: "/create/image-to-video",
    label: "Image to video",
    hint: "Use a still image as a visual reference for an editable storyboard.",
    icon: ImageIcon,
    meta: "Reference led",
  },
  {
    href: "/create/text-to-image",
    label: "Image studio",
    hint: "Create a key visual or explore an art direction.",
    icon: Sparkles,
    meta: "Image",
  },
  {
    href: "/create/podcast",
    label: "Audio to video",
    hint: "Build a visual sequence around a recording, voice or music.",
    icon: AudioLines,
    meta: "Audio",
  },
];


export function HomeDashboard({
  user,
  emailVerified = true,
  generations,
  generationsHasMore,
  balance,
  transactions,
  projectsCount,
  projects = [],
  dataStatus = {
    generations: "ready",
    balance: "ready",
    transactions: "ready",
    projects: "ready",
  },
}: {
  user: { name: string; email: string; image: string | null };
  emailVerified?: boolean;
  generations: GenerationResult[];
  generationsHasMore: boolean;
  balance: CreditBalance | null;
  transactions: CreditTransaction[];
  projectsCount: string | null;
  projects?: Project[];
  dataStatus?: {
    generations: "ready" | "unavailable";
    balance: "ready" | "unavailable";
    transactions: "ready" | "unavailable";
    projects: "ready" | "unavailable";
  };
}) {
  const firstName = user.name.split(" ")[0] ?? user.name;
  const inFlight = generations.filter((item) => isInFlight(item.status));
  const activeProjects = projects.filter((project) =>
    isActiveProject(project.status),
  );
  // The newest in-flight job drives the "Generating:" banner. The API reports
  // status but no progress percentage, so the bar is indeterminate and the
  // elapsed time is real; nothing is interpolated.
  const currentRun = inFlight[0] ?? null;
  const hasUnavailableData = hasDashboardUnavailableData(dataStatus);

  return (
    <div className="studio-dashboard mx-auto max-w-[1440px] space-y-8 px-5 pt-5 pb-9 sm:px-6">
      {/* Approved composition (studio_dashboard frame): centred hero, prompt
          hub, pill shortcuts. Real data only; the frame's engine/token
          telemetry is not authored because V2 has no such contract. */}
      <section className="studio-hero">
        <div className="studio-hero-glow" aria-hidden="true" />
        <div className="studio-hero-inner">
          <span className="studio-hero-pill">
            <span className="studio-hero-dot" aria-hidden="true" />
            <LottieMark kind="sparkle" /> CREATIVE STUDIO
          </span>
          <h1 className="studio-hero-title">Create something vivid.</h1>
          <p className="studio-hero-sub">
            {emailVerified
              ? "What would you like to make today?"
              : "Verify your email to start creating videos and images."}
          </p>
          {emailVerified ? (
            <div className="studio-hero-prompt">
              <HomePromptBar />
            </div>
          ) : null}
          {emailVerified ? (
            <div className="studio-pill-row">
              {quickStarts.map(({ href, label, icon: Icon }) => (
                <Link className="studio-pill" href={href} key={href}>
                  <Icon className="size-4" aria-hidden="true" />
                  <span>{label}</span>
                </Link>
              ))}
              <Link className="studio-pill" href="/create">
                <ArrowRight className="size-4" aria-hidden="true" />
                <span>All workflows</span>
              </Link>
            </div>
          ) : null}
        </div>
      </section>

      {!emailVerified ? <VerificationNotice /> : null}
      {hasUnavailableData ? (
        <div
          className="rounded-xl border border-amber-400/30 bg-amber-400/10 p-4 text-sm text-amber-100"
          role="alert"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p>
              Some workspace data could not be loaded. Missing values are shown
              as unavailable, not zero.
            </p>
            <DashboardRefreshButton />
          </div>
        </div>
      ) : null}

      {currentRun ? (
        <section
          className="studio-run-banner"
          aria-label="Current generation"
          aria-live="polite"
        >
          <div className="studio-run-banner-head">
            <span className="studio-run-banner-title">
              <span className="studio-run-dot" aria-hidden="true" />
              Generating:{" "}
              {currentRun.title ?? TYPE_LABELS[currentRun.type] ?? currentRun.type}
            </span>
            <span className="studio-run-banner-meta">
              {currentRun.model_id ? <span>{currentRun.model_id}</span> : null}
              {currentRun.resolution ? <span>{currentRun.resolution}</span> : null}
              {formatElapsed(currentRun.created_at) ? (
                <span>{formatElapsed(currentRun.created_at)} elapsed</span>
              ) : null}
            </span>
          </div>
          <div
            className="studio-progress"
            role="progressbar"
            aria-valuetext="In progress, percentage not reported by the provider"
          >
            <span className="studio-progress-bar is-indeterminate" />
          </div>
          <div className="studio-progress-foot">
            <span>{currentRun.status}</span>
            {inFlight.length > 1 ? (
              <span>{inFlight.length} jobs in flight</span>
            ) : null}
            <Link href={`/generations/${currentRun.id}`} className="studio-text-link">
              Open <ArrowRight className="size-3.5" />
            </Link>
          </div>
        </section>
      ) : null}

      <section aria-labelledby="sessions-title">
        <div className="studio-section-head">
          <h2 id="sessions-title">Active production sessions</h2>
          <span className="studio-count">
            {dataStatus.projects === "ready"
              ? `${activeProjects.length} active · ${projectsCount ?? "?"} total`
              : "Projects unavailable"}
          </span>
        </div>
        {!emailVerified ? (
          <p className="text-muted-foreground text-sm">
            Creation tools unlock after email verification.
          </p>
        ) : dataStatus.projects === "unavailable" ? (
          <p className="text-muted-foreground text-sm" role="alert">
            Projects could not be loaded. Refresh to try again.
          </p>
        ) : (
          <div className="studio-session-row">
            {activeProjects.slice(0, 4).map((project) => (
              <Link
                key={project.id}
                className="studio-session-card"
                href={`/projects/${project.id}`}
              >
                <span className="studio-session-top">
                  <ProjectStatusBadge status={project.status} />
                  <span className="studio-session-meta">
                    {project.aspect_ratio} · {project.resolution}
                  </span>
                </span>
                <span className="studio-session-title">{project.title}</span>
                <span className="studio-session-foot">
                  {getProjectSummary(project).join(" · ")}
                </span>
              </Link>
            ))}
            <Link
              className="studio-session-card studio-session-empty"
              href="/create/text-to-video"
              aria-label="Start a new storyboard project"
            >
              <Sparkles className="size-5" aria-hidden="true" />
              <span className="studio-session-title">New project</span>
              <span className="studio-session-foot">
                Start from a brief or a reference image.
              </span>
            </Link>
          </div>
        )}
      </section>

      <section aria-labelledby="recent-generations-title">
        <div className="studio-section-head">
          <h2 id="recent-generations-title">Recent generations</h2>
          <div className="flex items-center gap-3">
            <span className="studio-count">
              {dataStatus.generations === "ready"
                ? `${formatDashboardCount(generations.length, generationsHasMore)} generations`
                : "Unavailable"}
            </span>
            {inFlight.length > 0 ? (
              <DashboardRefreshButton label="Refresh status" variant="ghost" />
            ) : null}
            <Link href="/generations" className="studio-text-link">
              View all <ArrowRight className="size-4" />
            </Link>
          </div>
        </div>
        {dataStatus.generations === "unavailable" ? (
          <p className="text-muted-foreground p-4 text-sm" role="alert">
            Generations could not be loaded. Refresh to try again.
          </p>
        ) : generations.length === 0 && emailVerified ? (
          <Link
            className="studio-empty-state"
            href="/create"
            aria-label="Start your first generation"
          >
            <Sparkles className="size-5" />
            <span>No generations yet</span>
            <ArrowRight className="ml-auto size-4" />
            <span className="studio-hover-note" role="tooltip">
              Your finished and in-progress media will appear here.
            </span>
          </Link>
        ) : !emailVerified ? (
          <p className="text-muted-foreground p-4 text-sm">
            Verify your email to view your generations.
          </p>
        ) : (
          <div className="studio-generation-grid">
            {generations.slice(0, 4).map((item) => (
              <Link
                key={item.id}
                href={`/generations/${item.id}`}
                className="studio-generation-card"
              >
                <span className="studio-generation-media" aria-hidden="true">
                  <Play className="size-5" />
                </span>
                <span className="studio-generation-body">
                  <span className="studio-generation-title">
                    {item.title ?? TYPE_LABELS[item.type] ?? item.type}
                  </span>
                  {isInFlight(item.status) ? (
                    <span
                      className="studio-progress"
                      role="progressbar"
                      aria-valuetext="In progress, percentage not reported by the provider"
                    >
                      <span className="studio-progress-bar is-indeterminate" />
                    </span>
                  ) : null}
                  <span className="studio-generation-foot">
                    <GenerationStatusBadge status={item.status} />
                    <span className="studio-session-meta">
                      {item.created_at
                        ? formatDistanceToNow(new Date(item.created_at), {
                            addSuffix: true,
                          })
                        : ""}
                    </span>
                  </span>
                </span>
              </Link>
            ))}
          </div>
        )}
      </section>

      <section className="studio-account-strip">
        <span className="studio-account-avatar">
          {user.image ? (
            <img src={user.image} alt="" />
          ) : (
            firstName.slice(0, 1).toUpperCase()
          )}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">
            {user.name}
          </span>
          <span className="studio-project-meta">{user.email}</span>
        </span>
        <span className="studio-account-balance">
          <Coins className="size-4" />
          {dataStatus.balance === "ready" && balance
            ? `${balance.credits.toLocaleString()} credits`
            : "Balance unavailable"}
        </span>
        <Link href="/customer-portal" className="studio-text-link">
          Billing <ArrowUpRight className="size-4" />
        </Link>
      </section>
      <span className="sr-only">
        {dataStatus.transactions === "ready"
          ? `${transactions.length} recent credit transactions`
          : "Recent credit transactions unavailable"}
      </span>
    </div>
  );
}
