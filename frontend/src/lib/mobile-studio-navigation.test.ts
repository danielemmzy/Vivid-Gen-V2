import assert from "node:assert/strict";
import test from "node:test";
import { mobileStudioNavigation } from "./mobile-studio-navigation.ts";

void test("mobile studio navigation only highlights the matching top-level destination", () => {
  assert.deepEqual(
    mobileStudioNavigation("/create/text-to-video").map(({ label, active }) => [
      label,
      active,
    ]),
    [
      ["Generations", false],
      ["Create", true],
      ["Projects", false],
      ["Storage", false],
    ],
  );
});

void test("mobile studio navigation links to the supported V2 destinations", () => {
  assert.deepEqual(
    mobileStudioNavigation("/dashboard").map(({ href }) => href),
    ["/generations", "/create", "/projects", "/storage"],
  );
});

void test("a child screen marks its exact destination active", () => {
  assert.equal(
    mobileStudioNavigation("/projects/project_123").find(
      ({ label }) => label === "Projects",
    )?.active,
    true,
  );
});
