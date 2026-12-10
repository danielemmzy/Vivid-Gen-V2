"""Host-only preflight and launcher for the internal-network Playwright runner."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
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

    verifier = BACKEND_ROOT / "scripts" / "verify_isolated_test_runtime.py"
    try:
        subprocess.run(
            [sys.executable, str(verifier)],
            cwd=BACKEND_ROOT,
            env=os.environ.copy(),
            check=True,
            capture_output=True,
            text=True,
            timeout=40,
        )
    except Exception:
        return fail("Browser tests refused: Docker project isolation preflight failed")

    # The API probe performs read-only live PostgreSQL and Redis identity checks.
    request = urllib.request.Request(
        "http://127.0.0.1:58001/__test/isolation",
        headers={"Accept": "application/json", "Cache-Control": "no-store"},
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            identity = json.loads(response.read())
        if identity != {"isolated": True, "instance_id": instance}:
            return fail("Browser tests refused: live database/Redis identity did not match")
    except (urllib.error.URLError, TimeoutError, ValueError):
        return fail("Browser tests refused: live database/Redis identity could not be verified")

    token = hashlib.sha256(f"vividgen-p0-test-browser-preflight:{instance}".encode()).hexdigest()
    runner_env = os.environ.copy()
    runner_env["VIVIDGEN_TEST_PREFLIGHT_TOKEN"] = token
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
