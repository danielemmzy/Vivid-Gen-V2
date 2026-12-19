"use client";

import { useEffect, useRef, useState } from "react";
import { getProject } from "~/actions/projects";
import type { Character, Project, Shot } from "~/actions/projects";
import { isProjectInFlight } from "~/components/projects/status-badges";
import { getPollingDelay, shouldSchedulePoll } from "~/lib/polling-control";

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
 */
export function useProjectPoll(initial: FullProject, intervalMs = 4000) {
  const [project, setProject] = useState(initial);
  const [visible, setVisible] = useState(
    () => typeof document === "undefined" || !document.hidden,
  );
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlight = useRef(false);
  const errorCount = useRef(0);
  const [retryTick, setRetryTick] = useState(0);

  useEffect(() => {
    setProject(initial);
    errorCount.current = 0;
  }, [initial.id, initial.status]);

  useEffect(() => {
    const onVisibilityChange = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => document.removeEventListener("visibilitychange", onVisibilityChange);
  }, []);

  useEffect(() => {
    const anyShotInFlight = project.shots.some(
      (s) =>
        s.status === "pending" ||
        s.status === "queued" ||
        s.status === "processing",
    );
    if (!shouldSchedulePoll({
      visible,
      terminal: !isProjectInFlight(project.status) && !anyShotInFlight,
      inFlight: inFlight.current,
    })) return;

    let cancelled = false;
    timer.current = setTimeout(() => {
      inFlight.current = true;
      void (async () => {
        try {
          const next = await getProject(project.id);
          errorCount.current = 0;
          inFlight.current = false;
          if (!cancelled) setProject(next);
        } catch {
          errorCount.current += 1;
          inFlight.current = false;
          if (!cancelled) setRetryTick((tick) => tick + 1);
        }
      })();
    }, getPollingDelay(errorCount.current, intervalMs));

    return () => {
      cancelled = true;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [project, intervalMs, retryTick, visible]);

  return project;
}
