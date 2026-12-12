import assert from "node:assert/strict";
import test from "node:test";
import { generationLibraryViewState } from "./generation-library-model.ts";

test("a failed request is never presented as an empty or no-match library", () => {
  assert.equal(
    generationLibraryViewState({
      hasItems: false,
      hasFilters: false,
      hasError: true,
    }),
    "error",
  );
  assert.equal(
    generationLibraryViewState({
      hasItems: false,
      hasFilters: true,
      hasError: true,
    }),
    "error",
  );
});

test("empty and filtered-empty library states stay distinct", () => {
  assert.equal(
    generationLibraryViewState({
      hasItems: false,
      hasFilters: false,
      hasError: false,
    }),
    "empty",
  );
  assert.equal(
    generationLibraryViewState({
      hasItems: false,
      hasFilters: true,
      hasError: false,
    }),
    "no-results",
  );
});

test("populated results are shown even when a later page request reports an error", () => {
  assert.equal(
    generationLibraryViewState({
      hasItems: true,
      hasFilters: true,
      hasError: true,
    }),
    "results",
  );
});
