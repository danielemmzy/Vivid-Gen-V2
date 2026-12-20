export function isNextRedirectError(error: unknown) {
  return (
    typeof error === "object" &&
    error !== null &&
    "digest" in error &&
    typeof error.digest === "string" &&
    error.digest.startsWith("NEXT_REDIRECT;")
  );
}

export async function readDashboard<T>(read: Promise<T>): Promise<T | null> {
  try {
    return await read;
  } catch (error) {
    if (isNextRedirectError(error)) throw error;
    return null;
  }
}

export function formatDashboardCount(count: number, hasMore: boolean) {
  return hasMore ? `${count}+` : String(count);
}

export function processingMetricLabel(hasMore: boolean) {
  return hasMore ? "Processing (recent)" : "Processing";
}

/** Project statuses that belong in "Active production sessions". */
export const ACTIVE_PROJECT_STATUSES = [
  "draft",
  "planning",
  "awaiting_approval",
  "generating",
  "assembling",
] as const;

export function isActiveProject(status: string) {
  return (ACTIVE_PROJECT_STATUSES as readonly string[]).includes(status);
}

/**
 * Elapsed time for an in-flight generation.
 *
 * The API exposes no progress percentage or step count, so a screen may only
 * state how long the job has been running. Returns `null` for an unparseable
 * or missing timestamp rather than inventing a value.
 */
export function formatElapsed(
  createdAt: string | null | undefined,
  now: number = Date.now(),
) {
  if (!createdAt) return null;
  const started = Date.parse(createdAt);
  if (Number.isNaN(started)) return null;
  const seconds = Math.max(0, Math.floor((now - started) / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${seconds % 60}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${minutes % 60}m`;
}

export type DashboardDataStatus = Record<
  "generations" | "balance" | "transactions" | "projects",
  "ready" | "unavailable"
>;

export function hasDashboardUnavailableData(status: DashboardDataStatus) {
  return Object.values(status).some((value) => value === "unavailable");
}
