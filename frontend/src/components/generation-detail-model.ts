/** Return a bounded, non-empty title suitable for the generation rename API. */
export function normalizeGenerationTitle(value: string): string | null {
  const title = value.trim();
  if (!title || title.length > 200) return null;
  return title;
}

export function beginGenerationTitleEdit(committedTitle: string | null) {
  return { draft: committedTitle ?? "", editing: true } as const;
}

export function cancelGenerationTitleEdit(committedTitle: string | null) {
  return { draft: committedTitle ?? "", editing: false } as const;
}

export function confirmGenerationTitleEdit(serverTitle: string | null) {
  return { draft: serverTitle ?? "", editing: false } as const;
}

export function isGenerationPollCurrent(
  requestVersion: number,
  currentVersion: number,
): boolean {
  return requestVersion === currentVersion;
}

export function canDownloadGeneration(
  status: string,
  outputUrl: string | null,
): boolean {
  return status === "completed" && Boolean(outputUrl);
}
