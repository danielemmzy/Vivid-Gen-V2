import assert from "node:assert/strict";
import test from "node:test";

import { withPasswordResetTokenLock } from "./password-reset-lock.ts";

void test("only one concurrent request owns a reset token lock", async () => {
  let held = false;
  const database = {
    async $transaction<T>(callback: (transaction: { $queryRaw<T>(query: TemplateStringsArray, ...values: unknown[]): Promise<T> }) => Promise<T>) {
      const transaction = {
        async $queryRaw<T>() {
          if (held) return [{ locked: false }] as T;
          held = true;
          return [{ locked: true }] as T;
        },
      };
      try {
        return await callback(transaction);
      } finally {
        held = false;
      }
    },
  };

  let releaseFirst!: () => void;
  const firstStarted = new Promise<void>((resolve) => {
    releaseFirst = resolve;
  });
  const first = withPasswordResetTokenLock(
    database,
    "token",
    async () => {
      await firstStarted;
      return "first";
    },
    () => "busy",
  );
  await new Promise((resolve) => setImmediate(resolve));
  const second = withPasswordResetTokenLock(database, "token", async () => "second", () => "busy");

  assert.equal(await second, "busy");
  releaseFirst();
  assert.equal(await first, "first");
});
