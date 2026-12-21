#!/usr/bin/env python3
"""Refuse a deployment whose release manifest does not bind the candidate.

Guards: template status, commit identity, environment identity, digest-pinned
images, and agreement with the runtime env file. Prints a compact summary only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


def fail(message: str) -> "NoReturn":  # type: ignore[name-defined]
    print(f"RELEASE MANIFEST REFUSED: {message}", file=sys.stderr)
    raise SystemExit(1)


def read_runtime_env(path: str) -> dict[str, str]:
    values: dict[str, str] = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("--sha", required=True)
    parser.add_argument("--env", required=True)
    parser.add_argument("--runtime-env", required=True)
    args = parser.parse_args()

    with open(args.manifest, encoding="utf-8") as handle:
        manifest = json.load(handle)

    if manifest.get("status") != "approved":
        fail("manifest status is not 'approved' (a template is not a receipt)")
    if manifest.get("candidate", {}).get("git_sha") != args.sha:
        fail("manifest candidate SHA does not match the deployment candidate")
    if manifest.get("target_environment") != args.env:
        fail("manifest target_environment does not match the deployment environment")

    images = manifest.get("images", {})
    for name in ("api", "frontend"):
        reference = images.get(name, "")
        if not DIGEST.search(reference):
            fail(f"{name} image is not pinned by digest")

    runtime = read_runtime_env(args.runtime_env)
    for name in ("api", "frontend"):
        key = f"{name.upper()}_IMAGE"
        if runtime.get(key) != images.get(name):
            fail(f"{key} in {args.runtime_env} does not match the manifest digest")

    migrations = manifest.get("migrations", {})
    if not migrations.get("alembic_head"):
        fail("manifest does not record the Alembic head")
    if not migrations.get("prisma_migrations_present"):
        fail("manifest does not record the Prisma migration authority")

    schema = manifest.get("schema", {})
    if not schema.get("alembic_head"):
        fail("manifest does not record schema.alembic_head")
    if not schema.get("rollback_compatible_heads"):
        fail("manifest does not record schema.rollback_compatible_heads")
    history = schema.get("prisma_migrations")
    if not isinstance(history, list) or not history:
        fail("manifest does not record schema.prisma_migrations (Prisma migration history)")
    for entry in history:
        if not entry.get("migration_name") or not entry.get("checksum"):
            fail("every approved Prisma migration needs a name and checksum")

    rollback = manifest.get("rollback", {})
    for name in ("api", "frontend"):
        if not DIGEST.search(rollback.get(name, "")):
            fail(f"rollback {name} image is not pinned by digest")

    print(
        "RELEASE MANIFEST OK: "
        f"sha={args.sha[:12]} env={args.env} alembic={migrations['alembic_head']} "
        f"api={images['api'].split('@')[1][:19]} frontend={images['frontend'].split('@')[1][:19]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
