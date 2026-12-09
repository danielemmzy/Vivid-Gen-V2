"use client";

import { useEffect, useRef, useState } from "react";
import { getProject } from "~/actions/projects";
import type { Character, Project, Shot } from "~/actions/projects";
import { shouldPollProject } from "~/lib/project-poll-status";

type FullProject = Project & { shots: Shot[]; characters: Character[] };

/**
 * gap-closure: production-progress.tsx has said "This updates
 * automatically — no need to refresh" since it was written, but nothing
 * backed that claim — the Project detail page is a server component that
 * fetches once per load, with no polling/SSE/WebSocket anywhere. This
 * hook is what makes that text true: polls GET /projects/{id}
 * (backend/app/routers/projects.py) every `intervalMs` while the project
 * is in a non-terminal state, mirroring hooks/use-generation-poll.ts's
 * same pattern for a single generation.
 *
 * Scheduling notes (performance audit):
 * - `enabled: false` lets a caller that already polls the same resource (the
 *   editor route runs its own project loop) avoid a second 4 s poller.
 * - The timer is re-armed after a failed request. The old shape only
 *   re-armed when `setProject` produced a new object, so one transient
 *   failure silently stopped polling altogether.
 * - While the tab is hidden the request is skipped and the timer re-arms;
 *   becoming visible fetches immediately, so the user does not wait a full
 *   interval to see fresh state.
 */
export function useProjectPoll(
  initial: FullProject,
  {
    intervalMs = 4000,
    enabled = true,
  }: { intervalMs?: number; enabled?: boolean } = {},
) {
  const [project, setProject] = useState(initial);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    // Re-sync whenever the server sends a new version of the project. `status`
    // alone was not enough: a rename (PATCH /projects/{id}) changes only the
    // title/description, so a `router.refresh()` used to leave the heading
    // showing the old name until a full page load.
    setProject(initial);
  }, [
    initial.id,
    initial.status,
    initial.title,
    initial.description,
    initial.shots,
    initial.characters,
  ]);

  useEffect(() => {
    if (!enabled) return;

    if (!shouldPollProject(project.status, project.shots)) {
      return;
    }

    const projectId = project.id;
    let cancelled = false;
    let inFlight = false;

    const clearTimer = () => {
      if (timer.current) {
        clearTimeout(timer.current);
        timer.current = null;
      }
    };

    const schedule = () => {
      if (cancelled) return;
      clearTimer();
      timer.current = setTimeout(() => void tick(), intervalMs);
    };

    const tick = async () => {
      if (cancelled) return;
      // Browsers throttle background timers anyway; skipping the request
      // entirely avoids the wake-up cost and any server work it would cause.
      if (typeof document !== "undefined" && document.hidden) {
        schedule();
        return;
      }
      if (inFlight) return;
      inFlight = true;
      try {
        const next = await getProject(projectId);
        if (!cancelled) setProject(next);
      } catch {
        // Transient network/backend errors are retried on the next tick.
      } finally {
        inFlight = false;
      }
      schedule();
    };

    const onVisibilityChange = () => {
      if (document.hidden) {
        clearTimer();
        return;
      }
      clearTimer();
      void tick();
    };

    schedule();
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      cancelled = true;
      clearTimer();
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [project, intervalMs, enabled]);

  return project;
}
