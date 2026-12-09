import assert from "node:assert/strict";
import test from "node:test";
import { submitDirectorPlan } from "./director-submission.ts";

const projectInput = {
  title: "A short film",
  description: "A short film about a lighthouse.",
  aspect_ratio: "16:9",
  resolution: "720p",
};

const planInput = {
  prompt: "A short film about a lighthouse.",
  duration_seconds: 30,
  aspect_ratio: "16:9",
  resolution: "720p",
  quality_mode: "balanced" as const,
  style: "cinematic",
};

void test("planning retry reuses the saved project and does not create a duplicate", async () => {
  let projectCreates = 0;
  const startedProjectIds: string[] = [];
  const createProjectKeys: string[] = [];
  const createProject = async (_input: typeof projectInput, key: string) => {
    projectCreates += 1;
    createProjectKeys.push(key);
    return { id: "project-1" };
  };
  const startPlan = async (projectId: string) => {
    startedProjectIds.push(projectId);
    return startedProjectIds.length === 1
      ? { ok: false as const, message: "Queue unavailable" }
      : { ok: true as const, data: {} };
  };

  const first = await submitDirectorPlan({
    projectInput,
    planInput,
    idempotencyKey: "director-key-1",
    createProject,
    startPlan,
  });
  assert.equal(first.kind, "retry");
  if (first.kind !== "retry") return;

  const second = await submitDirectorPlan({
    projectId: first.projectId,
    projectInput,
    planInput: first.planInput,
    idempotencyKey: "director-key-1",
    createProject,
    startPlan,
  });

  assert.deepEqual(second, { kind: "started", projectId: "project-1" });
  assert.equal(projectCreates, 1);
  assert.deepEqual(createProjectKeys, ["director-key-1"]);
  assert.deepEqual(startedProjectIds, ["project-1", "project-1"]);
});

void test("uncertain project creation does not start planning or pretend it succeeded", async () => {
  let planningStarts = 0;
  const result = await submitDirectorPlan({
    projectInput,
    planInput,
    idempotencyKey: "director-key-2",
    createProject: async () => {
      throw new Error("connection lost");
    },
    startPlan: async () => {
      planningStarts += 1;
      return { ok: true as const, data: {} };
    },
  });

  assert.equal(result.kind, "project_unconfirmed");
  assert.equal(planningStarts, 0);
  if (result.kind === "project_unconfirmed") {
    assert.equal(result.idempotencyKey, "director-key-2");
    assert.deepEqual(result.projectInput, projectInput);
    assert.deepEqual(result.planInput, planInput);
  }
});

void test("retry after an uncertain project response reuses the same create key", async () => {
  const keys: string[] = [];
  let attempts = 0;
  const create = async (_input: typeof projectInput, key: string) => {
    keys.push(key);
    attempts += 1;
    if (attempts === 1) throw new Error("response lost");
    return { id: "project-replayed" };
  };
  const startPlan = async () => ({ ok: true as const, data: {} });
  const first = await submitDirectorPlan({
    projectInput,
    planInput,
    idempotencyKey: "same-create-key",
    createProject: create,
    startPlan,
  });
  assert.equal(first.kind, "project_unconfirmed");
  if (first.kind !== "project_unconfirmed") return;

  const second = await submitDirectorPlan({
    projectInput: first.projectInput,
    planInput: first.planInput,
    idempotencyKey: first.idempotencyKey,
    createProject: create,
    startPlan,
  });

  assert.deepEqual(second, { kind: "started", projectId: "project-replayed" });
  assert.deepEqual(keys, ["same-create-key", "same-create-key"]);
});

void test("authentication redirects escape project creation error handling", async () => {
  const redirect = Object.assign(new Error("Redirecting"), {
    digest: "NEXT_REDIRECT;push;/auth/sign-in;307;",
  });

  await assert.rejects(
    submitDirectorPlan({
      projectInput,
      planInput,
      idempotencyKey: "director-key-3",
      createProject: async () => {
        throw redirect;
      },
      startPlan: async () => ({ ok: true as const, data: {} }),
    }),
    (error: unknown) => error === redirect,
  );
});
