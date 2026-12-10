import assert from "node:assert/strict";
import test from "node:test";
import {
  clearDirectorResume,
  readDirectorResume,
  saveDirectorResume,
} from "./director-resume.ts";

class MemoryStorage {
  values = new Map<string, string>();
  getItem(key: string) { return this.values.get(key) ?? null; }
  setItem(key: string, value: string) { this.values.set(key, value); }
  removeItem(key: string) { this.values.delete(key); }
}

const resume = {
  projectInput: { title: "Film", description: "Film", aspect_ratio: "16:9", resolution: "720p" },
  planInput: { prompt: "Film brief", duration_seconds: 30, aspect_ratio: "16:9", resolution: "720p", quality_mode: "balanced" as const, style: "cinematic" },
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
