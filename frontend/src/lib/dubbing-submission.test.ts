import assert from "node:assert/strict";
import test from "node:test";
import { readDubbingSubmission, submitDubbing } from "./dubbing-submission.ts";

function harness() {
  const values = new Map<string, string>();
  const storage = {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => {
      values.set(key, value);
    },
    removeItem: (key: string) => {
      values.delete(key);
    },
  };
  const requests: { request: unknown; key: string }[] = [];
  const completions: { scope: string; key: string }[] = [];
  let uploads = 0;
  let responseLost = true;
  return {
    storage,
    requests,
    completions,
    uploadCount: () => uploads,
    dependencies: {
      upload: async () => {
        uploads += 1;
        return `owner/validated/upload-${uploads}.mp4`;
      },
      begin: async () => "stable-dubbing-key",
      complete: (scope: string, key: string) => {
        completions.push({ scope, key });
      },
      create: async (request: unknown, key: string) => {
        requests.push({ request, key });
        if (responseLost) {
          responseLost = false;
          throw new Error("response lost");
        }
        return { id: "one-generation" };
      },
    },
  };
}
const settings = { target_language: "es", lip_sync: true };
const file = new File(["synthetic"], "source.mp4", { type: "video/mp4" });

void test("lost response then reload reuses the saved upload, request and action identity", async () => {
  const h = harness();
  await assert.rejects(
    submitDubbing({ ownerId: "owner", file, settings, ...h }),
    /response lost/,
  );
  const pending = readDubbingSubmission("owner", h.storage);
  assert.ok(pending);
  assert.equal(
    pending.request.source_video_s3_key,
    "owner/validated/upload-1.mp4",
  );
  assert.equal(pending.idempotencyKey, "stable-dubbing-key");
  const result = await submitDubbing({
    ownerId: "owner",
    file: null,
    settings,
    ...h,
  });
  assert.deepEqual(result, { id: "one-generation" });
  assert.equal(h.uploadCount(), 1);
  assert.deepEqual(h.requests[0], h.requests[1]);
  assert.deepEqual(h.completions, [
    { scope: "generation:dubbing:owner", key: "stable-dubbing-key" },
  ]);
  assert.equal(readDubbingSubmission("owner", h.storage), null);
});

void test("unresolved intent cannot be silently replaced by changed settings or another file", async () => {
  const h = harness();
  await assert.rejects(
    submitDubbing({ ownerId: "owner", file, settings, ...h }),
    /response lost/,
  );
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file: null,
      settings: { ...settings, target_language: "fr" },
      ...h,
    }),
    /unresolved/i,
  );
  await assert.rejects(
    submitDubbing({ ownerId: "owner", file, settings, ...h }),
    /unresolved/i,
  );
  assert.equal(h.uploadCount(), 1);
  assert.equal(h.requests.length, 1);
});

void test("another signed-in account cannot recover the previous owner's intent", async () => {
  const h = harness();
  await assert.rejects(
    submitDubbing({ ownerId: "owner", file, settings, ...h }),
    /response lost/,
  );
  assert.equal(readDubbingSubmission("other-owner", h.storage), null);
  assert.ok(readDubbingSubmission("owner", h.storage));
});

void test("unavailable browser persistence prevents remote generation submission", async () => {
  const h = harness();
  const storage = {
    ...h.storage,
    setItem: () => {
      throw new Error("storage unavailable");
    },
  };
  await assert.rejects(
    submitDubbing({ ownerId: "owner", file, settings, ...h, storage }),
    /storage unavailable/,
  );
  assert.equal(h.requests.length, 0);
});
