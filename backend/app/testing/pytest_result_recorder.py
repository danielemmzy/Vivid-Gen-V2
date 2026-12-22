"""Structured pytest result recorder for acceptance evidence.

Loaded with `-p app.testing.pytest_result_recorder` and writes one JSON file
when `VIVIDGEN_PYTEST_RESULTS_JSON` is set. The acceptance verdict policy reads
that file instead of scraping terminal output, so exact node ids and outcomes
(skipped, xfailed, xpassed, failed, error) are machine-checkable.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_RESULTS: dict[str, str] = {}
_COLLECTION_ERRORS: list[str] = []


def _record(nodeid: str, outcome: str) -> None:
    if not nodeid:
        return
    previous = _RESULTS.get(nodeid)
    if previous == outcome:
        return
    if previous is None or previous == "passed":
        _RESULTS[nodeid] = outcome
        return
    if outcome == "passed":
        return
    # Any non-pass result wins over a pass; keep the more severe outcome.
    _RESULTS[nodeid] = outcome


def pytest_collectreport(report) -> None:
    if report.failed:
        _COLLECTION_ERRORS.append(str(getattr(report, "nodeid", "")) or "<collection>")


def pytest_runtest_logreport(report) -> None:
    nodeid = getattr(report, "nodeid", "")
    wasxfail = getattr(report, "wasxfail", None)
    when = getattr(report, "when", "")

    if when == "setup":
        if report.skipped:
            _record(nodeid, "xfailed" if wasxfail is not None else "skipped")
        elif report.failed:
            _record(nodeid, "error")
        return

    if when == "call":
        if wasxfail is not None:
            if report.skipped:
                _record(nodeid, "xfailed")
            elif report.failed:
                _record(nodeid, "xpassed")
            else:
                _record(nodeid, "xpassed")
        elif report.failed:
            _record(nodeid, "failed")
        elif report.skipped:
            _record(nodeid, "skipped")
        else:
            _record(nodeid, "passed")
        return

    if when == "teardown" and report.failed:
        _record(nodeid, "error")


def pytest_sessionfinish(session, exitstatus) -> None:
    destination = os.environ.get("VIVIDGEN_PYTEST_RESULTS_JSON")
    if not destination:
        return
    payload = {
        "schema_version": 1,
        "candidate_sha": os.environ.get("VIVIDGEN_PYTEST_CANDIDATE_SHA") or None,
        "run_id": os.environ.get("VIVIDGEN_PYTEST_RUN_ID") or None,
        "exitstatus": int(exitstatus),
        "collection_errors": list(_COLLECTION_ERRORS),
        "tests": [
            {"nodeid": nodeid, "outcome": _RESULTS[nodeid]}
            for nodeid in sorted(_RESULTS)
        ],
    }
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)
