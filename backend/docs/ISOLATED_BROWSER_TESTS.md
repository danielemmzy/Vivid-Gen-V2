# Isolated browser tests

The browser runner joins `vividgen-p0-test-isolated` and targets `http://test-frontend:3000` through Compose DNS. The network remains `internal: true`; browser traffic does not depend on Windows loopback publishing.

Run browser tests only through the host preflight launcher from `backend/`:

```powershell
python scripts/run_isolated_browser_tests.py
```

The launcher first verifies Docker Compose project/service labels, dedicated PostgreSQL and Redis volumes, localhost-only published ports, the dedicated internal network, and the service instance identity. It then calls the test API's read-only identity probe, which checks the live PostgreSQL cluster and Redis instance marker. Only after those checks does it set the instance-bound handshake and run the disposable `test-browser-runner` service. The runner and frontend use Playwright `1.65.0`, as pinned in `frontend/package-lock.json`.

The Playwright config rejects host loopback URLs, mismatched instance IDs, enabled external effects, and a missing or incorrect host-preflight handshake before global setup probes frontend identity. The handshake is a deterministic SHA-256 value bound to the test instance and browser-preflight purpose. This catches accidental direct runner invocations and arbitrary 64-hex tokens; it is an execution-order guard, not a security boundary against an operator with Docker access.

Preflight output and runner output are suppressed on failure so connection strings and test environment values are not copied into logs. Redis remains published only on `127.0.0.1:56479` for host-side backend tests.
