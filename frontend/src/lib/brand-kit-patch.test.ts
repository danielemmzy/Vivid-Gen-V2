import assert from "node:assert/strict";
import test from "node:test";
import { normalizeBrandKitPatch } from "./brand-kit-patch.ts";

void test("brand kit patch trims supported fields and clears optional text fields", () => {
  assert.deepEqual(
    normalizeBrandKitPatch({
      name: "  Summer  ",
      primary_color: " #ffcc00 ",
      secondary_color: " ",
      font_family: "  Inter  ",
      cta_text: " ",
    }),
    {
      name: "Summer",
      primary_color: "#ffcc00",
      secondary_color: null,
      font_family: "Inter",
      cta_text: null,
    },
  );
});
