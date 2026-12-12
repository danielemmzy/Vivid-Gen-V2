import assert from "node:assert/strict";
import test from "node:test";
import {
  clearDirectorResume,
  directorResumeFormValues,
  readDirectorResume,
  saveDirectorResume,
} from "./director-resume.ts";

class MemoryStorage {
  values = new Map<string, string>();
  getItem(key: string) {
    return this.values.get(key) ?? null;
  }
  setItem(key: string, value: string) {
    this.values.set(key, value);
  }
  removeItem(key: string) {
    this.values.delete(key);
  }
}

const resume = {
  projectInput: {
    title: "Film",
    description: "Film",
    aspect_ratio: "16:9",
    resolution: "720p",
  },
  planInput: {
    prompt: "Film brief",
    duration_seconds: 30,
    aspect_ratio: "16:9",
    resolution: "720p",
    quality_mode: "balanced" as const,
    style: "cinematic",
  },
  idempotencyKey: "request-1",
};

void test("Director resume survives refresh before and after project creation", () => {
  const storage = new MemoryStorage() as unknown as Storage;
  saveDirectorResume("studio", resume, storage);
  assert.deepEqual(readDirectorResume("studio", storage), resume);
  saveDirectorResume("studio", { ...resume, projectId: "project-1" }, storage);
  assert.equal(readDirectorResume("studio", storage)?.projectId, "project-1");
  clearDirectorResume("studio", storage);
  assert.equal(readDirectorResume("studio", storage), null);
});

void test("Director form recovery restores every saved planning setting", () => {
  const saved = {
    ...resume,
    projectInput: {
      ...resume.projectInput,
      description: "Original user brief",
    },
    planInput: {
      ...resume.planInput,
      prompt: "Normalized Director prompt",
      duration_seconds: 90,
      aspect_ratio: "9:16",
      resolution: "1080p",
      quality_mode: "best" as const,
      model_id: "model-7",
      target_platform: "youtube_shorts",
      style: "documentary",
    },
  };

  assert.deepEqual(directorResumeFormValues(saved, "plan"), {
    prompt: "Normalized Director prompt",
    duration: 90,
    aspectRatio: "9:16",
    resolution: "1080p",
    quality: "best",
    style: "documentary",
    modelId: "model-7",
    platform: "youtube_shorts",
  });
  assert.deepEqual(directorResumeFormValues(saved, "project"), {
    ...directorResumeFormValues(saved, "plan"),
    prompt: "Original user brief",
  });
});
