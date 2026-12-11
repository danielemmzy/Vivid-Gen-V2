import assert from "node:assert/strict";
import test from "node:test";
import { getActiveSidebarUrl } from "./sidebar-menu-navigation.ts";

const urls = ["/dashboard", "/create", "/create/text-to-video", "/projects"];

void test("project detail routes keep the Projects destination active", () => {
  assert.equal(getActiveSidebarUrl("/projects/project-123", urls), "/projects");
});

void test("the most specific create destination is active for a workflow route", () => {
  assert.equal(
    getActiveSidebarUrl("/create/text-to-video", urls),
    "/create/text-to-video",
  );
});

void test("similar path prefixes do not activate an unrelated destination", () => {
  assert.equal(getActiveSidebarUrl("/projects-old", urls), null);
});
