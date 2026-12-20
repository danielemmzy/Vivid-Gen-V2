/** Pure stored-file lifecycle display and eligibility rules (30-day trash). */

export const TRASH_RETENTION_DAYS = 30;

export type StoredFileStatus =
  | "available"
  | "reconciliation_required"
  | "trashed"
  | "deletion_pending"
  | "deleted";

export interface LifecycleFile {
  status: StoredFileStatus;
  retention_until: string | null;
}

export function describeStoredFileStatus(status: StoredFileStatus): string {
  switch (status) {
    case "available":
      return "Available";
    case "trashed":
      return "In trash";
    case "deletion_pending":
      return "Deletion pending";
    case "deleted":
      return "Deleted";
    default:
      return "Size reconciliation pending";
  }
}

export function canTrash(file: LifecycleFile): boolean {
  return file.status === "available";
}

export function canRestore(file: LifecycleFile, now: Date = new Date()): boolean {
  if (file.status !== "trashed" || !file.retention_until) return false;
  return new Date(file.retention_until).getTime() > now.getTime();
}

export function canDeletePermanently(
  file: LifecycleFile,
  now: Date = new Date(),
): boolean {
  if (file.status !== "trashed" || !file.retention_until) return false;
  return new Date(file.retention_until).getTime() <= now.getTime();
}

/** One human-readable sentence about where a file sits in the recovery window. */
export function describeRetention(
  file: LifecycleFile,
  now: Date = new Date(),
): string | null {
  if (!file.retention_until) return null;
  const deadline = new Date(file.retention_until);
  if (Number.isNaN(deadline.getTime())) return null;
  if (deadline.getTime() <= now.getTime()) return "Recovery window closed";
  return `Restorable until ${deadline.toLocaleDateString()}`;
}
