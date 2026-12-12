export type GenerationLibraryViewState =
  | "error"
  | "empty"
  | "no-results"
  | "results";

export function generationLibraryViewState({
  hasItems,
  hasFilters,
  hasError,
}: {
  hasItems: boolean;
  hasFilters: boolean;
  hasError: boolean;
}): GenerationLibraryViewState {
  if (hasItems) return "results";
  if (hasError) return "error";
  return hasFilters ? "no-results" : "empty";
}
