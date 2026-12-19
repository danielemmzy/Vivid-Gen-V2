"use client";

import { useEffect, useRef, useState } from "react";
import { getGeneration, type GenerationResult } from "~/actions/generation";
import { isInFlight } from "~/components/generation-status-badge";
import { getPollingDelay, shouldSchedulePoll } from "~/lib/polling-control";

/**
 * Polls GET /generations/{id} (backend/app/routers/generations.py) while the
 * generation is in a non-terminal state, using the REAL backend states from
 * core/constants.py::GenerationStatus. Stops automatically once the backend
 * reports completed/failed/refunded — never invents a frontend-only
 * "done" state.
 */
export function useGenerationPoll(
  initial: GenerationResult,
  intervalMs = 4000,
) {
  const [generation, setGeneration] = useState(initial);
  const [visible, setVisible] = useState(
    () => typeof document === "undefined" || !document.hidden,
  );
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlight = useRef(false);
  const errorCount = useRef(0);
  const [retryTick, setRetryTick] = useState(0);

  useEffect(() => {
    setGeneration(initial);
    errorCount.current = 0;
  }, [initial.id]);

  useEffect(() => {
    const onVisibilityChange = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => document.removeEventListener("visibilitychange", onVisibilityChange);
  }, []);

  useEffect(() => {
    if (!shouldSchedulePoll({
      visible,
      terminal: !isInFlight(generation.status),
      inFlight: inFlight.current,
    })) return;

    let cancelled = false;
    timer.current = setTimeout(() => {
      inFlight.current = true;
      void (async () => {
        try {
          const next = await getGeneration(generation.id);
          errorCount.current = 0;
          inFlight.current = false;
          if (!cancelled) setGeneration(next);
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
  }, [generation, intervalMs, retryTick, visible]);

  return generation;
}
