"""Host-only preflight and launcher for the internal-network Playwright runner."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = BACKEND_ROOT / "docker-compose.test.yml"


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def main() -> int:
    instance = os.environ.get("VIVIDGEN_TEST_INSTANCE_ID", "")
    if not instance or os.environ.get("VIVIDGEN_EXPECTED_TEST_INSTANCE_ID") != instance:
        return fail("Browser tests refused: isolated instance identity is missing or mismatched")

    token = hashlib.sha256(f"vividgen-p0-test-browser-preflight:{instance}".encode()).hexdigest()
    runner_env = os.environ.copy()
    runner_env["VIVIDGEN_TEST_PREFLIGHT_TOKEN"] = token

    verifier = BACKEND_ROOT / "scripts" / "verify_isolated_test_runtime.py"
    try:
        subprocess.run(
            [sys.executable, str(verifier)],
            cwd=BACKEND_ROOT,
            env=runner_env,
            check=True,
            capture_output=True,
            text=True,
            timeout=40,
        )
    except Exception:
        return fail("Browser tests refused: Docker project isolation preflight failed")

    # The API probe is read-only and runs inside the verified API container so
    # it can reach PostgreSQL/Redis despite Windows loopback routing limits.
    try:
        service = subprocess.run(
            ["docker", "compose", "-p", "vividgen-p0-test", "-f", str(COMPOSE_FILE),
             "ps", "-q", "test-api"],
            cwd=BACKEND_ROOT,
            env=runner_env,
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        ).stdout.strip()
        if not service:
            return fail("Browser tests refused: isolated API service identity is unavailable")
        probe = subprocess.run(
            ["docker", "exec", service, "curl", "-fsS", "http://127.0.0.1:8000/__test/isolation"],
            cwd=BACKEND_ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=12,
        )
        identity_result = json.loads(probe.stdout)
        if identity_result != {"isolated": True, "instance_id": instance}:
            return fail("Browser tests refused: live database/Redis identity did not match")
    except Exception:
        return fail("Browser tests refused: live database/Redis identity could not be verified")

    command = [
        "docker", "compose", "-p", "vividgen-p0-test", "-f", str(COMPOSE_FILE),
        "--profile", "browser-tests", "run", "--rm",
        "-e", f"VIVIDGEN_TEST_PREFLIGHT_TOKEN={token}", "test-browser-runner",
    ]
    try:
        result = subprocess.run(
            command, cwd=BACKEND_ROOT, env=runner_env, timeout=1800,
            capture_output=True, text=True,
        )
    except Exception:
        return fail("Browser runner could not be started; command output was suppressed")
    if result.returncode:
        return fail(f"Browser runner exited with status {result.returncode}; output was suppressed")
    print("Isolated browser tests completed successfully")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
