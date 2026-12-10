"""Read-only Docker identity check used before integration/browser test actions."""

from __future__ import annotations

import os
import sys
import argparse
from pathlib import Path

backend_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend_root))

from app.testing.isolation import (
    IsolatedTestTarget,
    UnsafeTestEnvironment,
    verify_isolated_test_docker,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--backend-only",
        action="store_true",
        help="verify PostgreSQL, Redis, and the test API without requiring the browser app",
    )
    args = parser.parse_args()
    instance_id = os.environ.get("VIVIDGEN_TEST_INSTANCE_ID")
    if not instance_id or os.environ.get("VIVIDGEN_EXPECTED_TEST_INSTANCE_ID") != instance_id:
        raise UnsafeTestEnvironment("The expected test instance identity is missing or mismatched")
    target = IsolatedTestTarget(
        instance_id=instance_id,
        database_url="",
        redis_url="",
        postgres_cluster_name=f"vividgen-test-{instance_id}",
    )
    verify_isolated_test_docker(target, require_frontend=not args.backend_only)
    print("isolated Docker project, volumes, network, service labels and bound ports verified")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except UnsafeTestEnvironment as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc
