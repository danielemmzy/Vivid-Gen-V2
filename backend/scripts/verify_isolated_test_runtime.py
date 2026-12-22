"""Read-only Docker identity check used before integration/browser test actions."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from uuid import UUID

backend_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(backend_root))

from app.testing.isolation import (
    IsolatedTestTarget,
    UnsafeTestEnvironment,
    expected_compose_project,
    verify_isolated_test_docker,
)


def _canonical_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    phase = parser.add_mutually_exclusive_group()
    phase.add_argument(
        "--infrastructure-only",
        action="store_true",
        help="verify only PostgreSQL and Redis before migrations",
    )
    phase.add_argument(
        "--backend-only",
        action="store_true",
        help="verify PostgreSQL, Redis, the API and worker without requiring the browser app",
    )
    args = parser.parse_args()

    instance_id = os.environ.get("VIVIDGEN_TEST_INSTANCE_ID")
    if not instance_id or not _canonical_uuid(instance_id):
        raise UnsafeTestEnvironment("The isolated test instance identity must be a canonical UUID")
    if os.environ.get("VIVIDGEN_EXPECTED_TEST_INSTANCE_ID") != instance_id:
        raise UnsafeTestEnvironment("The expected test instance identity is missing or mismatched")
    if (
        os.environ.get("APP_ENV") != "test"
        or os.environ.get("VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED") != "true"
    ):
        raise UnsafeTestEnvironment("The host command must declare the isolated test environment")

    compose_project = os.environ.get("VIVIDGEN_TEST_COMPOSE_PROJECT", "")
    if compose_project != expected_compose_project(instance_id):
        raise UnsafeTestEnvironment(
            "The run-specific Compose project does not match the test instance"
        )
    target = IsolatedTestTarget(
        instance_id=instance_id,
        database_url="",
        redis_url="",
        postgres_cluster_name=f"vividgen-test-{instance_id}",
        compose_project=compose_project,
    )
    if args.infrastructure_only:
        verify_isolated_test_docker(
            target,
            require_frontend=False,
            required_services=("test-postgres", "test-redis"),
        )
        print("isolated PostgreSQL/Redis volumes, network, labels and bound ports verified")
        return 0
    verify_isolated_test_docker(target, require_frontend=not args.backend_only)
    if args.backend_only:
        print("isolated PostgreSQL/Redis/API/worker runtime verified")
    else:
        print("isolated Docker project, volumes, network, service labels and bound ports verified")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except UnsafeTestEnvironment as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc
