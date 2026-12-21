"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { revalidatePath } from "next/cache";
import { buildProjectListSearch } from "~/components/projects/projects-library-model";
import { auth } from "~/lib/auth";
import { BackendError, backendFetch } from "~/lib/backend";
import type {
  EditorTimelineDocument,
  EditorTimelineV2,
} from "~/components/projects/editor/types";

async function userId() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  return session.user.id;
}

// This is the "movie"/storyboard feature — verified in
// backend/app/routers/projects.py + services/movie/service.py. It is NOT a
// generic folder/asset organizer: a project has characters (reference-image
// identity sheets) and shots (individual generations), and gets assembled
// into a final video.

import type { PlanningJob, ProductionPlan } from "~/actions/director";

export interface Project {
  id: string;
  title: string;
  description: string | null;
  status: string;
  aspect_ratio: string;
  resolution: string;
  output_url: string | null;
  error_message: string | null;
  // V2: set once POST /projects/{id}/plan has been called — see actions/director.ts
  production_plan: ProductionPlan | null;
  // gap-closure (0007): points at this project's most recent Production
  // run — see actions/productions.ts for the full Production/DAG/
  // budget/attempts surface. Not the source of truth for history (a
  // project can have multiple productions) but is what the UI polls.
  current_production_id: string | null;
  /** 0028: non-null while the project is archived (PD-77/PD-78). */
  archived_at?: string | null;
  editor_timeline?: EditorTimeline | EditorTimelineV2 | null;
  // Server-owned editor read model (plan section 4.2). `latest_render` is the
  // most recent *master* RenderJob, so the editor can show real status and
  // staleness instead of trusting Project.status alone.
  timeline_revision?: number;
  rendered_revision?: number | null;
  rendered_render_job_id?: string | null;
  latest_render?: EditorRenderJob | null;
  edit_unlocked?: boolean;
  captions_available?: boolean;
  asset_catalog_version?: string | null;
  preview_started?: boolean;
  // The newest background Director run for this project (backend
  // app/services/planning.py::planning_job_dict). `GET /projects/{id}` carries
  // it so a reloaded storyboard screen can resume polling instead of
  // re-submitting the brief.
  planning_job?: PlanningJob | null;
}

export type EditorRenderStatus =
  | "queued"
  | "preparing"
  | "rendering"
  | "uploading"
  | "completed"
  | "failed";

/** Mirrors backend/app/services/editor/snapshot.py::render_job_dict. */
export interface EditorRenderJob {
  id: string;
  purpose: "master" | "preview";
  status: EditorRenderStatus;
  step: string | null;
  progress: number | null;
  timeline_revision: number | null;
  shot_versions: Record<string, string | null>;
  output_url: string | null;
  duration_seconds: number | null;
  truncated: boolean;
  error: string | null;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface EditorShotVersion {
  id: string;
  status: string;
  selected: boolean;
  created_at: string | null;
  completed_at: string | null;
  duration_seconds: number | null;
  error_message: string | null;
  preview_url?: string;
  thumbnail_url?: string | null;
  preview_generation_id?: string;
  preview_expires_at?: string;
}

export interface EditorShotEstimate {
  shot_id: string;
  model_id: string;
  duration_seconds: number;
  credits: number;
  provider_cost_usd: number;
  balance: number;
  affordable: boolean;
  read_only: boolean;
  basis: string;
}

export interface Shot {
  id: string;
  order_index: number;
  scene_number?: number | null;
  status: string;
  prompt: string;
  camera_notes: string | null;
  duration_seconds: number;
  timeline_duration_seconds?: number | null;
  character_ids: string[];
  generation_id: string | null;
  // V2 (B08): past generation_ids for this shot, oldest first
  generation_history: string[];
  reference_shot_id?: string | null;
  product_id?: string | null;
  continuity_mode?: string;
  // Playback fields are only populated for a completed generation the caller
  // owns whose object lives under generations/{user_id}/.
  preview_url?: string | null;
  thumbnail_url?: string | null;
  preview_generation_id?: string | null;
  preview_expires_at?: string | null;
}

export interface Character {
  id: string;
  name: string;
  locked_version: number;
  reference_urls: string[];
  voice_id: string | null;
}

export interface EditorAsset {
  id: string;
  type: string;
  file_name: string;
  mime_type: string | null;
  duration_seconds: number | null;
  preview_url: string;
  created_at: string | null;
  /** Alias of `preview_url` kept for the legacy StudioEditor. */
  url: string;
  // Legacy StudioEditor-only fields (the project-audio endpoint does not return
  // them); optional so new editor code does not depend on them.
  source?: string;
  source_generation_id?: string | null;
  scene_number?: number | null;
}

export interface EditorTimeline {
  // The server stores v2 and upgrades v1 on save; both are readable.
  version: 1 | 2;
  // Server-owned (see docs/EDITOR_AND_ASSET_LIBRARY_PLAN.md §4.3). Send the
  // last value this client received as `base_revision`; never invent one.
  revision?: number;
  clips: Array<{
    id: string;
    shotId: string;
    title: string;
    prompt: string;
    duration: number;
    trimStart: number;
    trimEnd: number;
    transition: "none" | "fade" | "dissolve" | "wipe";
    volume: number;
    muted: boolean;
  }>;
  textLayers: Array<{
    id: string;
    text: string;
    start: number;
    duration: number;
    style: "title" | "caption" | "label";
  }>;
  audioLayers: Array<{
    id: string;
    name: string;
    assetId: string | null;
    start: number;
    duration: number;
    volume: number;
    kind: "music" | "voice" | "sfx";
    loop?: boolean;
  }>;
  aspectRatio: string;
  zoom: number;
  selectedId: string | null;
}

export async function getProjectAssetUploadUrl(
  fileName: string,
  mimeType: string,
  fileSizeBytes: number,
) {
  const uid = await userId();
  return backendFetch<{ url: string; key: string; upload_id: string }>(
    uid,
    "/uploads/presign",
    {
      method: "POST",
      body: JSON.stringify({
        file_name: fileName,
        content_type: mimeType,
        file_size_bytes: fileSizeBytes,
        purpose: "editor",
      }),
    },
  );
}

export async function listProjectAssets(
  projectId: string,
  kind: "audio" | "image" = "audio",
) {
  const uid = await userId();
  const query = kind === "audio" ? "" : `?kind=${kind}`;
  const result = await backendFetch<{
    assets: Array<Omit<EditorAsset, "url">>;
  }>(uid, `/projects/${projectId}/assets${query}`, { method: "GET" });
  return {
    assets: result.assets.map((asset) => ({
      ...asset,
      url: asset.preview_url,
    })),
  };
}

export async function registerProjectAsset(
  projectId: string,
  input: {
    key: string;
    file_name: string;
    mime_type: string;
    duration_seconds?: number | null;
    kind?: "audio" | "image";
  },
) {
  const uid = await userId();
  const result = await backendFetch<{
    asset: Omit<EditorAsset, "url">;
    idempotent?: boolean;
  }>(uid, `/projects/${projectId}/assets`, {
    method: "POST",
    body: JSON.stringify(input),
  });
  return {
    ...result,
    asset: { ...result.asset, url: result.asset.preview_url },
  };
}

export interface LibraryAsset {
  id: string;
  category: string;
  title: string;
  label: string | null;
  tags: string[];
  tier: "free" | "premium";
  render_kind: string;
  capabilities: string[];
  featured_in_editor: boolean;
  deprecated: boolean;
  license: {
    kind: string;
    commercial_use: boolean;
    attribution: string | null;
    url: string | null;
  };
  defaults: { position: string; size: string; opacity: number };
  /** Present on `text_plate` assets: where the paired text layer belongs. */
  text_slot: {
    position: "top_left" | "top_right" | "bottom_left" | "bottom_right";
    size: "sm" | "md" | "lg";
    max_chars: number;
  } | null;
  media: {
    format: string;
    mime_type: string;
    width: number | null;
    height: number | null;
    duration_seconds: number | null;
  };
  locked: boolean;
  lock_reason: string | null;
  /** Present only for entitled, non-locked assets. */
  media_url?: string;
  thumbnail_url?: string;
  media_expires_in?: number;
}

export interface AssetLibraryResponse {
  catalog_version: string;
  assets: LibraryAsset[];
  categories: Array<{ key: string; count: number }>;
  count: number;
  entitlement: { premium_assets: boolean; required_feature: string };
}

export async function getAssetLibrary(
  params: {
    category?: string;
    q?: string;
    tier?: "free" | "premium";
  } = {},
) {
  const uid = await userId();
  const search = new URLSearchParams();
  if (params.category) search.set("category", params.category);
  if (params.q?.trim()) search.set("q", params.q.trim());
  if (params.tier) search.set("tier", params.tier);
  const query = search.toString();
  return backendFetch<AssetLibraryResponse>(
    uid,
    `/assets/library${query ? `?${query}` : ""}`,
    { method: "GET" },
  );
}

export async function saveEditorTimeline(
  projectId: string,
  timeline: EditorTimeline,
  baseRevision = 0,
) {
  const uid = await userId();
  const result = await backendFetch<{
    saved: boolean;
    revision: number;
    editor_timeline: EditorTimeline;
    rendered_revision: number | null;
  }>(uid, `/projects/${projectId}/editor-timeline`, {
    method: "PUT",
    body: JSON.stringify({ timeline, base_revision: baseRevision }),
  });
  revalidatePath(`/projects/${projectId}`);
  return result;
}

export async function renderEditorTimeline(projectId: string) {
  const uid = await userId();
  const result = await backendFetch<{
    queued: boolean;
    production_id: string;
    message: string;
  }>(uid, `/projects/${projectId}/render-editor`, { method: "POST" });
  revalidatePath(`/projects/${projectId}`);
  return result;
}

export type EditorProject = Project & {
  shots: Shot[];
  characters: Character[];
};

type EditorErrorDetails = Record<string, unknown>;

function editorErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof BackendError) return error.message;
  return error instanceof Error && error.message ? error.message : fallback;
}

function editorErrorDetails(error: unknown): EditorErrorDetails {
  return error instanceof BackendError ? (error.details ?? {}) : {};
}

function editorErrorReasons(error: unknown): string[] {
  const details = editorErrorDetails(error);
  const errors = details.errors;
  if (!Array.isArray(errors)) return [];
  return errors
    .map((item) => {
      if (typeof item === "string") return item;
      if (!item || typeof item !== "object") return null;
      const path = (item as { path?: unknown }).path;
      const message = (item as { message?: unknown }).message;
      return `${typeof path === "string" ? path : "timeline"}: ${
        typeof message === "string" ? message : ""
      }`;
    })
    .filter((item): item is string => Boolean(item));
}

export type SaveEditorResult =
  | {
      ok: true;
      revision: number;
      timeline: EditorTimelineV2;
      renderedRevision: number | null;
    }
  | {
      ok: false;
      kind: "conflict";
      message: string;
      currentRevision: number;
      currentTimeline: EditorTimelineDocument | null;
    }
  | { ok: false; kind: "error"; message: string; reasons: string[] };

/**
 * Save with optimistic concurrency, returning expected failures as data.
 *
 * A 409 carries the server's current document so the editor can show a
 * conflict banner and reload instead of silently overwriting the other
 * session. Server actions redact thrown errors in production builds, so a
 * thrown BackendError would lose `current_revision` entirely.
 */
export async function saveEditorTimelineV2(
  projectId: string,
  timeline: EditorTimelineV2,
  baseRevision: number,
): Promise<SaveEditorResult> {
  const uid = await userId();
  try {
    const result = await backendFetch<{
      saved: boolean;
      revision: number;
      editor_timeline: EditorTimelineV2;
      rendered_revision: number | null;
    }>(uid, `/projects/${projectId}/editor-timeline`, {
      method: "PUT",
      body: JSON.stringify({ timeline, base_revision: baseRevision }),
    });
    revalidatePath(`/projects/${projectId}`);
    return {
      ok: true,
      revision: result.revision,
      timeline: result.editor_timeline,
      renderedRevision: result.rendered_revision ?? null,
    };
  } catch (error) {
    const details = editorErrorDetails(error);
    if (error instanceof BackendError && error.status === 409) {
      return {
        ok: false,
        kind: "conflict",
        message: error.message,
        currentRevision:
          typeof details.current_revision === "number"
            ? details.current_revision
            : 0,
        currentTimeline:
          (details.current_timeline as EditorTimelineDocument | null) ?? null,
      };
    }
    return {
      ok: false,
      kind: "error",
      message: editorErrorMessage(
        error,
        "The editor could not save your changes. Nothing was lost — try again.",
      ),
      reasons: editorErrorReasons(error),
    };
  }
}

export type RenderRequestResult =
  | { ok: true; message: string; jobId: string | null }
  | { ok: false; message: string; reason: string | null; reasons: string[] };

/** Queue the existing master-render workflow for the saved timeline. */
export async function requestEditorRender(
  projectId: string,
): Promise<RenderRequestResult> {
  const uid = await userId();
  try {
    const result = await backendFetch<{
      queued: boolean;
      production_id: string;
      render_job_id: string | null;
      message: string;
    }>(uid, `/projects/${projectId}/render-editor`, { method: "POST" });
    revalidatePath(`/projects/${projectId}`);
    return {
      ok: true,
      message: result.message,
      jobId: result.render_job_id ?? null,
    };
  } catch (error) {
    const details = editorErrorDetails(error);
    return {
      ok: false,
      message: editorErrorMessage(
        error,
        "The edited video could not be queued for rendering.",
      ),
      reason: typeof details.reason === "string" ? details.reason : null,
      reasons: editorErrorReasons(error),
    };
  }
}

export interface PreviewRenderAccepted {
  render_job_id: string;
  status: EditorRenderStatus;
  purpose: "preview";
  preview_max_seconds: number;
  preview_resolution: string;
  message: string;
}

/**
 * Queue the dedicated 420p preview job. It never reserves credits or touches
 * the master pointer; the UI keeps showing the previous preview on failure.
 */
export async function queuePreviewRender(
  projectId: string,
): Promise<
  | { ok: true; job: PreviewRenderAccepted }
  | { ok: false; message: string; reason: string | null; reasons: string[] }
> {
  const uid = await userId();
  try {
    const job = await backendFetch<PreviewRenderAccepted>(
      uid,
      `/projects/${projectId}/preview-render`,
      { method: "POST" },
    );
    return { ok: true, job };
  } catch (error) {
    const details = editorErrorDetails(error);
    return {
      ok: false,
      message: editorErrorMessage(error, "The preview could not be queued."),
      reason: typeof details.reason === "string" ? details.reason : null,
      reasons: editorErrorReasons(error),
    };
  }
}

export async function getRenderJob(projectId: string, jobId: string) {
  const uid = await userId();
  return backendFetch<EditorRenderJob>(
    uid,
    `/projects/${projectId}/render-jobs/${jobId}`,
    { method: "GET" },
  );
}

export async function listShotVersions(projectId: string, shotId: string) {
  const uid = await userId();
  return backendFetch<{
    shot_id: string;
    selected_generation_id: string | null;
    versions: EditorShotVersion[];
  }>(uid, `/projects/${projectId}/shots/${shotId}/versions`, {
    method: "GET",
  });
}

export async function estimateShot(projectId: string, shotId: string) {
  const uid = await userId();
  return backendFetch<EditorShotEstimate>(
    uid,
    `/projects/${projectId}/shots/${shotId}/estimate`,
    { method: "GET" },
  );
}

export async function listProjects(
  limit = 50,
  offset = 0,
  query = "",
  status = "",
  cursor: string | null = null,
  archived = false,
) {
  const uid = await userId();
  return backendFetch<{
    projects: Project[];
    limit: number;
    offset: number;
    archived: boolean;
    /** True when at least one older project exists beyond this page. */
    has_more: boolean;
    next_cursor: string | null;
  }>(
    uid,
    `/projects?${buildProjectListSearch(limit, offset, query, status, cursor, archived)}`,
    {
      method: "GET",
    },
  );
}

/** POST /projects/{id}/archive — hides the project from the active library. */
export async function archiveProject(projectId: string) {
  const uid = await userId();
  const result = await backendFetch<Project>(
    uid,
    `/projects/${projectId}/archive`,
    { method: "POST" },
  );
  revalidatePath("/projects");
  revalidatePath(`/projects/${projectId}`);
  return result;
}

/** POST /projects/{id}/unarchive — restores it (PD-77: one active project). */
export async function unarchiveProject(projectId: string) {
  const uid = await userId();
  const result = await backendFetch<Project>(
    uid,
    `/projects/${projectId}/unarchive`,
    { method: "POST" },
  );
  revalidatePath("/projects");
  revalidatePath(`/projects/${projectId}`);
  return result;
}

export async function getProject(id: string) {
  const uid = await userId();
  return backendFetch<EditorProject>(uid, `/projects/${id}`, {
    method: "GET",
  });
}

export async function createProject(input: {
  title: string;
  description?: string;
  aspect_ratio?: string;
  resolution?: string;
  idempotencyKey: string;
}) {
  const uid = await userId();
  const result = await backendFetch<Project>(uid, "/projects", {
    method: "POST",
    headers: { "Idempotency-Key": input.idempotencyKey },
    body: JSON.stringify({
      title: input.title,
      description: input.description,
      aspect_ratio: input.aspect_ratio ?? "16:9",
      resolution: input.resolution ?? "1080p",
    }),
  });
  revalidatePath("/projects");
  return result;
}

/**
 * PATCH /projects/{id} — rename a project and/or edit its description.
 *
 * Only the keys present in `changes` are sent, so a title-only rename cannot
 * clear the description; pass `description: null` to clear it deliberately.
 */
export async function updateProject(
  projectId: string,
  changes: { title?: string; description?: string | null },
) {
  const uid = await userId();
  const result = await backendFetch<Project>(uid, `/projects/${projectId}`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });
  revalidatePath("/projects");
  revalidatePath(`/projects/${projectId}`);
  return result;
}

export async function createCharacter(
  projectId: string,
  input: {
    name: string;
    description?: string;
    reference_s3_keys: string[];
    voice_id?: string;
  },
) {
  const uid = await userId();
  const result = await backendFetch<Character>(
    uid,
    `/projects/${projectId}/characters`,
    {
      method: "POST",
      body: JSON.stringify(input),
    },
  );
  revalidatePath(`/projects/${projectId}`);
  return result;
}

export async function addShot(
  projectId: string,
  input: {
    prompt: string;
    camera_notes?: string;
    duration_seconds?: number;
    character_ids?: string[];
    model_id?: string;
  },
) {
  const uid = await userId();
  const result = await backendFetch<Shot>(uid, `/projects/${projectId}/shots`, {
    method: "POST",
    body: JSON.stringify({ duration_seconds: 5, character_ids: [], ...input }),
  });
  revalidatePath(`/projects/${projectId}`);
  return result;
}

export async function submitShot(
  projectId: string,
  shotId: string,
  idempotencyKey: string,
) {
  const uid = await userId();
  const result = await backendFetch<Shot>(
    uid,
    `/projects/${projectId}/shots/${shotId}/submit`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
    },
  );
  revalidatePath(`/projects/${projectId}`);
  return result;
}

// POST /projects/{id}/shots/{shot_id}/regenerate — V2 (B08): a new attempt
// at this shot, keeping the previous one in history rather than losing it.
export async function regenerateShot(
  projectId: string,
  shotId: string,
  idempotencyKey: string,
  prompt?: string,
) {
  const uid = await userId();
  const result = await backendFetch<Shot>(
    uid,
    `/projects/${projectId}/shots/${shotId}/regenerate`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ prompt: prompt ?? null }),
    },
  );
  revalidatePath(`/projects/${projectId}`);
  return result;
}

// POST /projects/{id}/shots/{shot_id}/select-version
export async function selectShotVersion(
  projectId: string,
  shotId: string,
  generationId: string,
) {
  const uid = await userId();
  const result = await backendFetch<Shot>(
    uid,
    `/projects/${projectId}/shots/${shotId}/select-version`,
    {
      method: "POST",
      body: JSON.stringify({ generation_id: generationId }),
    },
  );
  revalidatePath(`/projects/${projectId}`);
  return result;
}

// POST /projects/{id}/cancel — gap-closure: previously there was no way
// to cancel an in-flight project anywhere in the API. See
// backend/app/services/movie/service.py::MovieService.cancel_project.
export async function cancelProject(projectId: string) {
  const uid = await userId();
  const result = await backendFetch<Project>(
    uid,
    `/projects/${projectId}/cancel`,
    { method: "POST" },
  );
  revalidatePath(`/projects/${projectId}`);
  return result;
}

export interface RenderJob {
  id: string;
  status: string;
  progress_percent: number;
  current_step: string | null;
  attempt: number;
  error: string | null;
  started_at: string | null;
  completed_at: string | null;
}

// GET /projects/{id}/render-job — gap-closure: previously the only render
// observability was Project.status (a 3-value string). See
// backend/app/models/render_job.py.
export async function getLatestRenderJob(projectId: string) {
  const uid = await userId();
  return backendFetch<{ render_job: RenderJob | null }>(
    uid,
    `/projects/${projectId}/render-job`,
    { method: "GET" },
  );
}
