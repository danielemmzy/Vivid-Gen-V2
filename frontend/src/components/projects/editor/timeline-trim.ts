export type TrimEdge = "start" | "end";

export interface TrimPatch {
  trimStart?: number;
  trimEnd?: number;
}

export interface TrimDeltaInput {
  edge: TrimEdge;
  trimStart: number;
  trimEnd: number;
  sourceDuration: number;
  deltaSeconds: number;
  minimumVisibleSeconds?: number;
}

/** Convert pointer/key movement into a valid edit to one side of a clip. */
export function trimPatchForDelta({
  edge,
  trimStart,
  trimEnd,
  sourceDuration,
  deltaSeconds,
  minimumVisibleSeconds = 0.2,
}: TrimDeltaInput): TrimPatch {
  const source = Math.max(
    0,
    Number.isFinite(sourceDuration) ? sourceDuration : 0,
  );
  const minimum = Math.min(
    source,
    Math.max(
      0,
      Number.isFinite(minimumVisibleSeconds) ? minimumVisibleSeconds : 0,
    ),
  );
  const start = Math.max(0, Math.min(source, trimStart));
  const end = Math.max(0, Math.min(source - start, trimEnd));
  const delta = Number.isFinite(deltaSeconds) ? deltaSeconds : 0;

  if (edge === "start") {
    const maximum = Math.max(0, source - end - minimum);
    return { trimStart: clamp(start + delta, 0, maximum) };
  }

  const maximum = Math.max(0, source - start - minimum);
  return { trimEnd: clamp(end - delta, 0, maximum) };
}

/** A normal arrow step is 0.1s; Shift+arrow makes a 1s adjustment. */
export function keyboardTrimDelta(
  key: string,
  shiftKey = false,
): number | null {
  const amount = shiftKey ? 1 : 0.1;
  if (key === "ArrowRight") return amount;
  if (key === "ArrowLeft") return -amount;
  return null;
}

function clamp(value: number, minimum: number, maximum: number): number {
  return Math.max(minimum, Math.min(maximum, value));
}
