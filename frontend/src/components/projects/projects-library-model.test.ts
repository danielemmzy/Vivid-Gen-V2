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

void test("every supported project status is reachable from the tab row", async () => {
  const { PROJECT_STATUS_TABS, normaliseProjectStatusFilter } = await import(
    "./projects-library-model.ts"
  );
  // Mirrors app/core/constants.py::ProjectStatus — no supported state is hidden.
  const backendStatuses = [
    "draft",
    "planning",
    "awaiting_approval",
    "cancelled",
    "generating",
    "assembling",
    "ready",
    "failed",
  ];
  const tabValues = PROJECT_STATUS_TABS.map((tab) => tab.value);
  assert.equal(new Set(tabValues).size, tabValues.length);
  for (const status of backendStatuses) {
    assert.ok(tabValues.includes(status as never), `missing tab for ${status}`);
  }
  // One tab carries one backend enum value: no invented aggregation.
  assert.equal(tabValues.filter((value) => value !== "all").length, backendStatuses.length);
  assert.equal(normaliseProjectStatusFilter("assembling"), "assembling");
  assert.equal(normaliseProjectStatusFilter("not-a-status"), "all");
  assert.equal(normaliseProjectStatusFilter(undefined), "all");
});

void test("a filtered empty result is never presented as an empty account", async () => {
  const { getProjectLibraryState } = await import("./projects-library-model.ts");
  assert.equal(getProjectLibraryState([], "", "generating"), "no-results");
  assert.equal(getProjectLibraryState([], "  ", ""), "empty");
});

void test("archive is a separate page scope, never implied by omission", async () => {
  const { buildProjectListSearch } = await import(
    "./projects-library-model.ts"
  );
  assert.equal(
    buildProjectListSearch(50, 0, "", "", null, true),
    "limit=50&offset=0&archived=true",
  );
  assert.equal(buildProjectListSearch(50, 0, "", "", null, false), "limit=50&offset=0");
  // A continuation must carry the same archive scope as its first page.
  const params = new URLSearchParams(
    buildProjectListSearch(50, 0, "", "", "opaque-cursor", true),
  );
  assert.equal(params.get("archived"), "true");
  assert.equal(params.get("cursor"), "opaque-cursor");
});

void test("a new empty project can still enter the Director", async () => {
  const { canStartDirectorPlan } = await import("./projects-library-model.ts");
  // The regression: the brief used to require completed shots, so an empty
  // project rendered "No scenes yet" with no entry point at all.
  assert.equal(canStartDirectorPlan("draft", 0), true);
  assert.equal(canStartDirectorPlan("failed", 0), true);
  assert.equal(canStartDirectorPlan("planning", 0), true);
  assert.equal(canStartDirectorPlan("awaiting_approval", 0), true);
  // Backend refuses planning from these states, so the UI must too.
  assert.equal(canStartDirectorPlan("cancelled", 0), false);
  assert.equal(canStartDirectorPlan("generating", 0), false);
  assert.equal(canStartDirectorPlan("ready", 0), false);
  // Once shots exist the storyboard (not the brief) is the entry point.
  assert.equal(canStartDirectorPlan("draft", 3), false);
});
