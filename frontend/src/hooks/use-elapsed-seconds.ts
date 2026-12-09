"use client";

import { useEffect, useState } from "react";

/**
 * Seconds elapsed since `active` turned true, reset when it turns false.
 * The AI Director is a single long request, so the forms show elapsed time
 * instead of a static "Planning…" label that looks frozen.
 */
export function useElapsedSeconds(active: boolean): number {
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    if (!active) return;
    const startedAt = Date.now();
    setSeconds(0);
    const id = window.setInterval(() => {
      setSeconds(Math.floor((Date.now() - startedAt) / 1000));
    }, 1000);
    return () => window.clearInterval(id);
  }, [active]);

  return active ? seconds : 0;
}
