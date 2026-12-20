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

void test("an authoritative no-admission refusal allows a corrected new intent", async () => {
  const h = harness();
  let unlocked = false;
  const dependencies = {
    ...h.dependencies,
    create: async () => ({
      admission: "refused" as const,
      idempotencyKey: "stable-dubbing-key",
      generationCreated: false as const,
      reservationCreated: false as const,
      message: "Correct the request before submitting again.",
    }),
  };
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file,
      settings,
      ...h,
      dependencies,
      onRefused: () => {
        unlocked = true;
      },
    }),
    /Correct the request/,
  );
  assert.equal(unlocked, true);
  assert.equal(readDubbingSubmission("owner", h.storage), null);
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file,
      settings: { ...settings, target_language: "fr" },
      ...h,
    }),
    /response lost/,
  );
  assert.equal(
    readDubbingSubmission("owner", h.storage)?.request.target_language,
    "fr",
  );
});

void test("lost first response then definitive retry refusal preserves the original identity", async () => {
  const h = harness();
  await assert.rejects(
    submitDubbing({ ownerId: "owner", file, settings, ...h }),
    /response lost/,
  );
  assert.equal(readDubbingSubmission("owner", h.storage)?.dispatched, true);
  let unlocked = false;
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file: null,
      settings,
      ...h,
      dependencies: {
        ...h.dependencies,
        create: async (_request, key) => {
          h.requests.push({ request: _request, key });
          return {
            admission: "refused" as const,
            idempotencyKey: key,
            generationCreated: false as const,
            reservationCreated: false as const,
            message: "correct the input",
          };
        },
      },
      onRefused: () => {
        unlocked = true;
      },
    }),
    /earlier dubbing submission/i,
  );
  assert.equal(unlocked, false);
  const pending = readDubbingSubmission("owner", h.storage);
  assert.equal(pending?.idempotencyKey, "stable-dubbing-key");
  assert.deepEqual(h.requests[0], h.requests[1]);
});

void test("dispatch marker is persisted before the request and survives a reload", async () => {
  const h = harness();
  let seenBeforeResponse: string | null = null;
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file,
      settings,
      storage: h.storage,
      dependencies: {
        ...h.dependencies,
        create: async () => {
          seenBeforeResponse = h.storage.getItem(
            "vivid:dubbing-submission:owner",
          );
          throw new Error("interrupted before response");
        },
      },
    }),
    /interrupted before response/,
  );
  const stored = JSON.parse(seenBeforeResponse ?? "{}") as { dispatched?: boolean };
  assert.equal(stored.dispatched, true);
  // Fresh in-memory state over the same browser storage models a reload.
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file: null,
      settings,
      storage: h.storage,
      dependencies: {
        ...h.dependencies,
        create: async (_request, key) => ({
          admission: "refused" as const,
          idempotencyKey: key,
          generationCreated: false as const,
          reservationCreated: false as const,
          message: "refused",
        }),
      },
    }),
    /earlier dubbing submission/i,
  );
  assert.ok(readDubbingSubmission("owner", h.storage));
});

void test("authoritative recovery clears the pending identity for a new intent", async () => {
  const h = harness();
  await assert.rejects(
    submitDubbing({ ownerId: "owner", file, settings, ...h }),
    /response lost/,
  );
  const recovered = await submitDubbing({
    ownerId: "owner",
    file: null,
    settings,
    ...h,
  });
  assert.deepEqual(recovered, { id: "one-generation" });
  assert.equal(readDubbingSubmission("owner", h.storage), null);
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file,
      settings: { ...settings, target_language: "fr" },
      storage: h.storage,
      dependencies: {
        ...h.dependencies,
        create: async (_request, key) => {
          h.requests.push({ request: _request, key });
          throw new Error("new intent response lost");
        },
      },
    }),
    /new intent response lost/,
  );
  assert.equal(h.uploadCount(), 2);
  assert.equal(
    readDubbingSubmission("owner", h.storage)?.request.target_language,
    "fr",
  );
});

void test("a plain 400 or a mismatched refusal cannot erase an uncertain identity", async () => {
  const h = harness();
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file,
      settings,
      ...h,
      dependencies: {
        ...h.dependencies,
        create: async () => {
          throw Object.assign(new Error("unconfirmed"), { status: 400 });
        },
      },
    }),
    /unconfirmed/,
  );
  assert.ok(readDubbingSubmission("owner", h.storage));
  await assert.rejects(
    submitDubbing({
      ownerId: "owner",
      file: null,
      settings,
      ...h,
      dependencies: {
        ...h.dependencies,
        create: async () => ({
          admission: "refused" as const,
          idempotencyKey: "another-action",
          generationCreated: false as const,
          reservationCreated: false as const,
          message: "wrong action",
        }),
      },
    }),
    /unconfirmed/i,
  );
  assert.ok(readDubbingSubmission("owner", h.storage));
});
