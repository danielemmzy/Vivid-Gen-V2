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

export type DashboardDataStatus = Record<
  "generations" | "balance" | "transactions" | "projects",
  "ready" | "unavailable"
>;

export function hasDashboardUnavailableData(status: DashboardDataStatus) {
  return Object.values(status).some((value) => value === "unavailable");
}
