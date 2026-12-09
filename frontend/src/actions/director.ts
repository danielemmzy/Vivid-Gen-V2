"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { revalidatePath } from "next/cache";
import { auth } from "~/lib/auth";
import { actionFailure, type ActionResult } from "~/lib/action-result";
import { backendFetch } from "~/lib/backend";

async function userId() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect("/auth/sign-in");
  return session.user.id;
}

// Matches backend/app/orchestration/production_plan.py exactly — keep in
// sync if that file changes, there is no shared codegen between the two
// repos today.
export interface ScenePlan {
  scene_number: number;
  duration_seconds: number;
  purpose: string;
  visual_type: "generated_video" | "generated_image" | "stock_video" | "stock_image" | "user_asset" | "text_graphic";
  visual_prompt: string;
  voiceover_line: string | null;
  camera_notes: string | null;
  requires_character_reference: boolean;
  requires_product_reference: boolean;
  // gap-closure: previously these two `requires_*_reference` flags had no
  // way to actually be acted on — character_id is what makes them real
  // (executor.py threads it into the actual generation). See
  // backend/app/orchestration/production_plan.py::ScenePlan.
  character_id: string | null;
  product_id?: string | null;
  source_asset_s3_key: string | null;
  // gap-closure (0006): pragmatic stock-asset substitute — see
  // backend/app/orchestration/asset_fetch.py. Only meaningful for
  // visual_type "stock_video"/"stock_image".
  stock_source_url: string | null;
  // Continuity is only legal between generated video scenes; see
  // backend/app/orchestration/plan_validator.py. Kept optional because the
  // backend supplies defaults.
  continuity_mode?: "none" | "character" | "previous_final_frame" | "scene_reference";
  reference_scene_number?: number | null;
  reference_image_s3_key?: string | null;
  source_license?: string | null;
  source_attribution?: string | null;
  source_provider?: string | null;
  source_external_id?: string | null;
}

export interface ProductionPlan {
  project_type: string;
  title: string;
  duration_seconds: number;
  aspect_ratio: string;
  resolution: string;
  target_platform: string | null;
  language: string;
  style: string | null;
  audience: string | null;
  goal: string | null;
  quality_mode: "low" | "medium" | "high" | "fast" | "balanced" | "best";
  video_engine?: "auto" | "wan" | "kling";
  budget_profile?: "short_form" | "long_form" | null;
  script: string | null;
  scenes: ScenePlan[];
  voiceover: { enabled: boolean; style: string | null; voice_id: string | null };
  music: { enabled: boolean; mood: string | null; genre: string | null };
  ambience?: { enabled: boolean; prompt: string | null };
  captions: { enabled: boolean; style: string };
  branding: { enabled: boolean; brand_kit_id: string | null };
}

export interface DirectorProject {
  id: string;
  title: string;
  description: string | null;
  status: string;
  aspect_ratio: string;
  resolution: string;
  output_url: string | null;
  error_message: string | null;
  production_plan: ProductionPlan | null;
}

/**
 * Mirrors backend/app/services/planning.py::planning_job_dict. The job runs in
 * the ARQ worker, so these values are the only honest signal about progress:
 * there is no per-scene percentage to report.
 */
export type PlanningJobStatus = "queued" | "running" | "succeeded" | "failed";

export interface PlanningJob {
  id: string;
  project_id: string;
  status: PlanningJobStatus;
  attempts: number;
  production_id: string | null;
  error: { code: string; message: string; errors: string[] } | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  elapsed_seconds: number | null;
  queue_wait_seconds: number | null;
  /** Present on the start/retry responses: true when an in-flight job was reused. */
  idempotent?: boolean;
}

export type PlanInput = {
  prompt: string;
  project_type?: string;
  duration_seconds?: number;
  aspect_ratio?: string;
  resolution?: string;
  quality_mode?: "low" | "medium" | "high" | "fast" | "balanced" | "best";
  model_id?: string;
  target_platform?: string;
  style?: string;
  audience?: string;
  language?: string;
  source_facts?: string;
};

// POST /projects/{id}/plan — synchronous Director call. Kept for callers that
// need the plan in the same response; the create screen uses `startPlanJob`.
export async function createPlan(
  projectId: string,
  input: PlanInput,
): Promise<ActionResult<DirectorProject & { production_id: string }>> {
  const uid = await userId();
  try {
    const result = await backendFetch<DirectorProject & { production_id: string }>(
      uid,
      `/projects/${projectId}/plan`,
      { method: "POST", body: JSON.stringify(input) },
    );
    revalidatePath(`/projects/${projectId}`);
    return { ok: true, data: result };
  } catch (error) {
    return actionFailure(error);
  }
}

// POST /projects/{id}/plan-jobs — 202 + a durable job. The window between the
// click and the storyboard no longer contains a model call.
export async function startPlanJob(
  projectId: string,
  input: PlanInput,
): Promise<ActionResult<PlanningJob>> {
  const uid = await userId();
  try {
    const result = await backendFetch<PlanningJob>(uid, `/projects/${projectId}/plan-jobs`, {
      method: "POST",
      body: JSON.stringify(input),
    });
    revalidatePath(`/projects/${projectId}`);
    return { ok: true, data: result };
  } catch (error) {
    return actionFailure(error);
  }
}

// GET /projects/{id}/plan-jobs/{jobId} — what the progress card polls.
export async function getPlanJob(
  projectId: string,
  jobId: string,
): Promise<ActionResult<PlanningJob>> {
  const uid = await userId();
  try {
    return {
      ok: true,
      data: await backendFetch<PlanningJob>(
        uid,
        `/projects/${projectId}/plan-jobs/${jobId}`,
        { method: "GET" },
      ),
    };
  } catch (error) {
    return actionFailure(error);
  }
}

// POST /projects/{id}/plan-jobs/{jobId}/retry — re-runs the same request the
// failed job stored, so the client never has to replay form state.
export async function retryPlanJob(
  projectId: string,
  jobId: string,
): Promise<ActionResult<PlanningJob>> {
  const uid = await userId();
  try {
    const result = await backendFetch<PlanningJob>(
      uid,
      `/projects/${projectId}/plan-jobs/${jobId}/retry`,
      { method: "POST" },
    );
    revalidatePath(`/projects/${projectId}`);
    return { ok: true, data: result };
  } catch (error) {
    return actionFailure(error);
  }
}

// POST /projects/{id}/approve-plan — creates real Shots from the stored
// (or an edited) plan. Still spends no credits.
//
// Returns a result instead of throwing: a rejected plan is a normal outcome
// the screen must explain scene by scene, and a thrown error loses that
// detail (see lib/action-result.ts).
export async function approvePlan(
  projectId: string,
  editedPlan?: ProductionPlan,
): Promise<
  ActionResult<
    DirectorProject & {
      shots: unknown[];
      skipped_scenes: { scene_number: number; reason: string }[];
      warnings?: string[];
    }
  >
> {
  const uid = await userId();
  try {
    const result = await backendFetch<
      DirectorProject & {
        shots: unknown[];
        skipped_scenes: { scene_number: number; reason: string }[];
        warnings?: string[];
      }
    >(uid, `/projects/${projectId}/approve-plan`, {
      method: "POST",
      body: JSON.stringify({ plan: editedPlan ?? null }),
    });
    revalidatePath(`/projects/${projectId}`);
    return { ok: true, data: result };
  } catch (error) {
    return actionFailure(error);
  }
}

// POST /projects/{id}/generate — the actual credit-spending step.
export async function generateProject(
  projectId: string,
): Promise<ActionResult<DirectorProject & { production_id: string; tasks_enqueued: number }>> {
  const uid = await userId();
  try {
    const result = await backendFetch<
      DirectorProject & { production_id: string; tasks_enqueued: number }
    >(uid, `/projects/${projectId}/generate`, { method: "POST" });
    revalidatePath(`/projects/${projectId}`);
    return { ok: true, data: result };
  } catch (error) {
    return actionFailure(error);
  }
}
