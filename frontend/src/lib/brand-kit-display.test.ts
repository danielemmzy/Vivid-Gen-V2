import assert from "node:assert/strict";
import test from "node:test";
import { getBrandKitAssetSummary } from "./brand-kit-display.ts";

void test("empty brand kits show a useful asset summary", () => {
  assert.equal(
    getBrandKitAssetSummary({
      logo: false,
      watermark: false,
      music: false,
      callToAction: false,
    }),
    "No assets set",
  );
});

void test("brand kit asset summary only lists available items", () => {
  assert.equal(
    getBrandKitAssetSummary({
      logo: true,
      watermark: false,
      music: true,
      callToAction: true,
    }),
    "Logo · Music · CTA",
  );
});
