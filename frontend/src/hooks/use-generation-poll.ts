"use client";

import { useEffect, useRef, useState } from "react";
import { getGeneration, type GenerationResult } from "~/actions/generation";
import { isInFlight } from "~/components/generation-status-badge";

/**
 * Polls GET /generations/{id} (backend/app/routers/generations.py) while the
 * generation is in a non-terminal state, using the REAL backend states from
 * core/constants.py::GenerationStatus. Stops automatically once the backend
 * reports completed/failed/refunded — never invents a frontend-only
 * "done" state.
 *
 * The timer is re-armed explicitly after every attempt (including a failed
 * one) instead of relying on `setGeneration` to re-run the effect; otherwise a
 * single network error silently ended polling. Requests are skipped while the
 * tab is hidden and fired immediately when it becomes visible again.
 */
export function useGenerationPoll(
  initial: GenerationResult,
  intervalMs = 4000,
) {
  const [generation, setGeneration] = useState(initial);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    setGeneration(initial);
  }, [initial.id]);

  useEffect(() => {
    if (!isInFlight(generation.status)) return;

    const generationId = generation.id;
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
      if (typeof document !== "undefined" && document.hidden) {
        schedule();
        return;
      }
      if (inFlight) return;
      inFlight = true;
      try {
        const next = await getGeneration(generationId);
        if (!cancelled) setGeneration(next);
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
  }, [generation, intervalMs]);

  return generation;
}
