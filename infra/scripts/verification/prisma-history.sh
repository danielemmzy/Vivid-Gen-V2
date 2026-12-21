#!/usr/bin/env bash
# Exact Prisma migration-history authority.
#
# Counting applied migrations is not enough: two different histories can contain
# the same number of migrations. This queries the actual metadata Prisma stores in
# `auth._prisma_migrations` (name, checksum, completion, rollback) and compares it
# to the approved history for the specific image pair.
#
# Inputs: $1 = path to the deployed-history JSON produced by the query below,
#         $2 = path to the approved-history JSON from the release manifest.
# Exit 0 only when the histories match exactly and none is failed/rolled back.
set -euo pipefail

DEPLOYED="$1"
APPROVED="$2"

python3 - "$DEPLOYED" "$APPROVED" <<'PY'
import json, sys

deployed = json.load(open(sys.argv[1]))
approved = json.load(open(sys.argv[2]))

def fail(msg):
    print(f"PRISMA HISTORY REFUSED: {msg}", file=sys.stderr)
    raise SystemExit(1)

if not isinstance(deployed, list) or not deployed:
    fail("no deployed Prisma migration records were read")
if not isinstance(approved, list) or not approved:
    fail("the release manifest records no approved Prisma history for this pair")

# Prisma records finished_at only for completed migrations, rolled_back_at for
# reversions, and leaves applied_steps_count short for partial failures.
bad = [
    m for m in deployed
    if not m.get("finished_at") or m.get("rolled_back_at") or (m.get("applied_steps_count") or 0) < 1
]
if bad:
    fail("deployed history contains failed, partial or rolled-back migrations: "
         + ", ".join(sorted({m.get("migration_name", "?") for m in bad})))

def signature(rows):
    return [(m["migration_name"], m["checksum"]) for m in rows]

if signature(deployed) != signature(approved):
    d = signature(deployed)
    a = signature(approved)
    only_d = [n for n, _ in d if (n, dict(d)[n]) not in a] if False else [x for x in d if x not in a]
    only_a = [x for x in a if x not in d]
    detail = []
    if only_a:
        detail.append("missing from the database: " + ", ".join(n for n, _ in only_a))
    if only_d:
        detail.append("not approved for this pair: " + ", ".join(n for n, _ in only_d))
    shared_names_diff_checksum = [
        n for n, c in d
        if any(n == an and c != ac for an, ac in a)
    ]
    if shared_names_diff_checksum:
        detail.append("checksum mismatch: " + ", ".join(sorted(set(shared_names_diff_checksum))))
    fail("; ".join(detail) or "histories differ")

print(f"PRISMA HISTORY OK: {len(deployed)} migrations match the approved history for this pair")
PY
