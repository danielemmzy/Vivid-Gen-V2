import assert from "node:assert/strict";
import test from "node:test";
import { isArticleSourceCurrent } from "./article-source-identity.ts";

void test("a delayed article response cannot attach to a newer URL", async () => {
  const requested = { url: "https://example.test/first", revision: 1 };
  let current = requested;
  let release!: (text: string) => void;
  let adopted: string | null = null;
  const response = new Promise<string>((resolve) => {
    release = resolve;
  });
  const reading = response.then((text) => {
    if (isArticleSourceCurrent(requested, current)) adopted = text;
  });
  current = { url: "https://example.test/second", revision: 2 };
  release("old source text");
  await reading;
  assert.equal(adopted, null);
});

void test("returning to the same URL does not authorize an older read", () => {
  const requested = { url: "https://example.test/article", revision: 1 };
  const current = { url: requested.url, revision: 3 };
  assert.equal(isArticleSourceCurrent(requested, current), false);
});

void test("only the exact reviewed source revision can authorize submission", () => {
  const reviewed = { url: "https://example.test/article", revision: 4 };
  assert.equal(isArticleSourceCurrent(reviewed, { ...reviewed }), true);
  assert.equal(isArticleSourceCurrent(null, reviewed), false);
  assert.equal(
    isArticleSourceCurrent(reviewed, {
      ...reviewed,
      url: "https://example.test/other",
    }),
    false,
  );
});
