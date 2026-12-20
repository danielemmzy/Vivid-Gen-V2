import assert from "node:assert/strict";
import test from "node:test";
import {
  getProjectLibraryState,
  getProjectStatusLabel,
  getProjectSummary,
} from "./projects-library-model.ts";

const project = {
  id: "project-1",
  title: "Lighthouse",
  description: "A short film about a lighthouse.",
  status: "awaiting_approval",
  aspect_ratio: "16:9",
  resolution: "720p",
  output_url: null,
  error_message: null,
  production_plan: { duration_seconds: 30 },
  current_production_id: null,
};

void test("project library uses human-readable status and real project metadata", () => {
  assert.equal(getProjectStatusLabel(project.status), "Needs review");
  assert.deepEqual(getProjectSummary(project), ["16:9 · 720p", "30s"]);
});

void test("project library distinguishes an account with no projects from no matches", () => {
  assert.equal(getProjectLibraryState([], "", ""), "empty");
  assert.equal(getProjectLibraryState([], "lighthouse", ""), "no-results");
  assert.equal(getProjectLibraryState([project], "", ""), "results");
});

void test("project list request uses only supported search and status filters", async () => {
  const { buildProjectListSearch } =
    await import("./projects-library-model.ts");
  assert.equal(
    buildProjectListSearch(25, 50, "  lighthouse  ", "ready"),
    "limit=25&offset=50&q=lighthouse&status=ready",
  );
  assert.equal(buildProjectListSearch(50, 0, "", ""), "limit=50&offset=0");
});

void test("project continuation carries the server cursor instead of a moving offset", async () => {
  const { buildProjectListSearch } =
    await import("./projects-library-model.ts");
  const params = new URLSearchParams(
    buildProjectListSearch(50, 0, "  launch  ", "ready", "opaque-cursor"),
  );
  assert.equal(params.get("cursor"), "opaque-cursor");
  assert.equal(params.has("offset"), false);
  assert.equal(params.get("q"), "launch");
  assert.equal(params.get("status"), "ready");
});
