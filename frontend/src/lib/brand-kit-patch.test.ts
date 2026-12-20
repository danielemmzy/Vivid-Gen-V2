import assert from "node:assert/strict";
import test from "node:test";
import {
  normalizeBrandKitPatch,
  validateBrandKitName,
} from "./brand-kit-patch.ts";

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

void test("brand kit name validation accepts trimmed names and explains blank names", () => {
  assert.equal(validateBrandKitName("  Studio identity  "), null);
  assert.equal(
    validateBrandKitName(" \t "),
    "Enter a name for this brand kit.",
  );
});

void test("caption style is optional and falls back to the backend default", () => {
  const withStyle = normalizeBrandKitPatch({
    name: "Studio",
    primary_color: null,
    secondary_color: null,
    font_family: null,
    cta_text: null,
    caption_style: "  bold  ",
  });
  assert.equal(withStyle.caption_style, "bold");
  const cleared = normalizeBrandKitPatch({
    name: "Studio",
    primary_color: null,
    secondary_color: null,
    font_family: null,
    cta_text: null,
    caption_style: "   ",
  });
  assert.equal(cleared.caption_style, "minimal");
  const untouched = normalizeBrandKitPatch({
    name: "Studio",
    primary_color: null,
    secondary_color: null,
    font_family: null,
    cta_text: null,
  });
  assert.equal("caption_style" in untouched, false);
});
