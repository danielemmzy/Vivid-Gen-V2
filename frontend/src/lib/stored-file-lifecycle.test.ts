import assert from "node:assert/strict";
import { test } from "node:test";

import {
  canDeletePermanently,
  canRestore,
  canTrash,
  describeRetention,
  describeStoredFileStatus,
} from "./stored-file-lifecycle.ts";

const NOW = new Date("2026-12-20T12:00:00Z");

test("only an available file can move to trash", () => {
  assert.equal(canTrash({ status: "available", retention_until: null }), true);
  assert.equal(
    canTrash({ status: "trashed", retention_until: "2027-01-01T00:00:00Z" }),
    false,
  );
  assert.equal(
    canTrash({ status: "deletion_pending", retention_until: null }),
    false,
  );
});

test("restore is offered only inside the recovery window", () => {
  assert.equal(
    canRestore(
      { status: "trashed", retention_until: "2027-01-19T12:00:00Z" },
      NOW,
    ),
    true,
  );
  assert.equal(
    canRestore(
      { status: "trashed", retention_until: "2026-12-19T12:00:00Z" },
      NOW,
    ),
    false,
  );
  assert.equal(canRestore({ status: "trashed", retention_until: null }, NOW), false);
});

test("permanent delete opens only after the window closes", () => {
  assert.equal(
    canDeletePermanently(
      { status: "trashed", retention_until: "2026-12-19T12:00:00Z" },
      NOW,
    ),
    true,
  );
  assert.equal(
    canDeletePermanently(
      { status: "trashed", retention_until: "2027-01-19T12:00:00Z" },
      NOW,
    ),
    false,
  );
  assert.equal(
    canDeletePermanently({ status: "available", retention_until: null }, NOW),
    false,
  );
});

test("retention wording never promises restoration after expiry", () => {
  assert.equal(
    describeRetention({ status: "trashed", retention_until: null }, NOW),
    null,
  );
  assert.equal(
    describeRetention(
      { status: "trashed", retention_until: "2026-12-19T12:00:00Z" },
      NOW,
    ),
    "Recovery window closed",
  );
  assert.match(
    describeRetention(
      { status: "trashed", retention_until: "2027-01-19T12:00:00Z" },
      NOW,
    ) ?? "",
    /^Restorable until /,
  );
});

test("status wording covers every lifecycle state", () => {
  assert.equal(describeStoredFileStatus("available"), "Available");
  assert.equal(describeStoredFileStatus("trashed"), "In trash");
  assert.equal(describeStoredFileStatus("deletion_pending"), "Deletion pending");
  assert.equal(describeStoredFileStatus("deleted"), "Deleted");
  assert.equal(
    describeStoredFileStatus("reconciliation_required"),
    "Size reconciliation pending",
  );
});
