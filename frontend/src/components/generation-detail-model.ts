/** Return a bounded, non-empty title suitable for the generation rename API. */
export function normalizeGenerationTitle(value: string): string | null {
  const title = value.trim();
  if (!title || title.length > 200) return null;
  return title;
}
