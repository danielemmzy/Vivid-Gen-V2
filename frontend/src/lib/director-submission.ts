export type DirectorProjectInput = {
  title: string;
  description: string;
  aspect_ratio: string;
  resolution: string;
};

export type DirectorPlanInput = {
  prompt: string;
  project_type?: string;
  duration_seconds: number;
  aspect_ratio: string;
  resolution: string;
  quality_mode: "fast" | "balanced" | "best";
  model_id?: string;
  target_platform?: string;
  style: string;
};

type ActionResult =
  | { ok: true; data: unknown }
  | { ok: false; message: string };

function rethrowNextRedirect(error: unknown): void {
  if (
    typeof error === "object" &&
    error !== null &&
    "digest" in error &&
    typeof error.digest === "string" &&
    error.digest.startsWith("NEXT_REDIRECT;")
  ) {
    throw error;
  }
}

export type DirectorSubmissionResult =
  | { kind: "started"; projectId: string }
  | {
      kind: "retry";
      projectId: string;
      planInput: DirectorPlanInput;
      message: string;
    }
  | {
      kind: "project_unconfirmed";
      message: string;
      projectInput: DirectorProjectInput;
      planInput: DirectorPlanInput;
      idempotencyKey: string;
    };

export async function submitDirectorPlan({
  projectId,
  idempotencyKey,
  projectInput,
  planInput,
  createProject,
  startPlan,
}: {
  projectId?: string;
  idempotencyKey: string;
  projectInput: DirectorProjectInput;
  planInput: DirectorPlanInput;
  createProject: (
    input: DirectorProjectInput,
    idempotencyKey: string,
  ) => Promise<{ id: string }>;
  startPlan: (
    projectId: string,
    input: DirectorPlanInput,
  ) => Promise<ActionResult>;
}): Promise<DirectorSubmissionResult> {
  let savedProjectId = projectId;
  if (!savedProjectId) {
    try {
      savedProjectId = (await createProject(projectInput, idempotencyKey)).id;
    } catch (error) {
      rethrowNextRedirect(error);
      return {
        kind: "project_unconfirmed",
        message:
          "We couldn't confirm whether your project was saved. Check Projects before starting again to avoid creating a duplicate.",
        projectInput,
        planInput,
        idempotencyKey,
      };
    }
  }

  try {
    const result = await startPlan(savedProjectId, planInput);
    if (result.ok) return { kind: "started", projectId: savedProjectId };
    return {
      kind: "retry",
      projectId: savedProjectId,
      planInput,
      message: result.message,
    };
  } catch (error) {
    rethrowNextRedirect(error);
    return {
      kind: "retry",
      projectId: savedProjectId,
      planInput,
      message:
        "We couldn't confirm whether the Director started. Retry from this saved project; no generation credits are used for planning.",
    };
  }
}
