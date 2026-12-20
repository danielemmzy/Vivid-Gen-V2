"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { auth } from "~/lib/auth";
import { backendFetch } from "~/lib/backend";

export interface StorageUsage {
  persistent_bytes: number;
  persistent_file_count: number;
  known_file_count: number;
  unverified_file_count: number;
  incomplete: boolean;
  categories: Record<
    string,
    { bytes: number; file_count: number; unverified_file_count: number }
  >;
  temporary_uploads: { reserved_bytes: number; count: number };
  account_quota_bytes: number | null;
  account_quota_configured: boolean;
}

export interface StoredFile {
  id: string;
  project_id: string | null;
  category: string;
  source_record_type: string;
  source_record_id: string | null;
  file_name: string;
  content_type: string | null;
  size_bytes: number | null;
  size_verified: boolean;
  status:
    | "available"
    | "reconciliation_required"
    | "trashed"
    | "deletion_pending"
    | "deleted";
  trashed_at: string | null;
  retention_until: string | null;
  created_at: string | null;
}

export async function getStorageUsage(): Promise<StorageUsage> {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");

  return backendFetch<StorageUsage>(session.user.id, "/uploads/storage-usage", {
    method: "GET",
  });
}

export async function listStoredFiles(
  input: {
    limit?: number;
    offset?: number;
    cursor?: string;
    category?: string;
    query?: string;
    view?: "active" | "trash";
  } = {},
) {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  const params = new URLSearchParams({ limit: String(input.limit ?? 50) });
  if (input.cursor) params.set("cursor", input.cursor);
  else params.set("offset", String(input.offset ?? 0));
  if (input.category) params.set("category", input.category);
  if (input.view && input.view !== "active") params.set("view", input.view);
  if (input.query?.trim()) params.set("q", input.query.trim());
  return backendFetch<{
    files: StoredFile[];
    limit: number;
    offset: number;
    total: number;
    has_more: boolean;
    next_cursor: string | null;
  }>(session.user.id, `/uploads/files?${params}`, { method: "GET" });
}

export async function trashStoredFile(fileId: string): Promise<StoredFile> {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  return backendFetch<StoredFile>(
    session.user.id,
    `/uploads/files/${encodeURIComponent(fileId)}/trash`,
    { method: "POST" },
  );
}

export async function restoreStoredFile(fileId: string): Promise<StoredFile> {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  return backendFetch<StoredFile>(
    session.user.id,
    `/uploads/files/${encodeURIComponent(fileId)}/restore`,
    { method: "POST" },
  );
}

export async function deleteStoredFilePermanently(
  fileId: string,
): Promise<StoredFile> {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  return backendFetch<StoredFile>(
    session.user.id,
    `/uploads/files/${encodeURIComponent(fileId)}`,
    { method: "DELETE" },
  );
}

export async function getStoredFileDownloadUrl(
  fileId: string,
): Promise<string> {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  const response = await backendFetch<{ url: string }>(
    session.user.id,
    `/uploads/files/${encodeURIComponent(fileId)}/download`,
    { method: "GET" },
  );
  return response.url;
}
