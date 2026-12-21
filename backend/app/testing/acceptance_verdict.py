"""Acceptance verdict rules, executable and negatively tested.

Kevin's refusal was not about the launcher's structure but about whether a run
can claim a complete verdict without the mandatory evidence. These rules are the
single source of truth for that decision and are unit-tested in
`tests/test_acceptance_verdict.py`, including the cases that must be refused:

* a report that is missing or unreadable,
* zero executed/passing tests,
* any skipped, flaky or unexpected browser result,
* a mandatory spec absent from the report,
* a partial run (diagnostic flags) presented as complete.

The PowerShell launcher calls `playwright_verdict.main` so the shipped rule and
the tested rule cannot drift.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


class VerdictError(RuntimeError):
    """Raised when a verdict must be refused (fail closed)."""


@dataclass(frozen=True)
class PlaywrightVerdict:
    passed: int
    unexpected: int
    skipped: int
    flaky: int
    required_specs: tuple[str, ...] = field(default_factory=tuple)

    @property
    def complete(self) -> bool:
        return (
            self.passed > 0
            and self.unexpected == 0
            and self.skipped == 0
            and self.flaky == 0
        )


def playwright_verdict(
    report: dict, *, required_specs: Iterable[str] = ()
) -> PlaywrightVerdict:
    """Reduce a Playwright JSON report to a verdict or refuse it."""
    stats = report.get("stats") if isinstance(report, dict) else None
    if not isinstance(stats, dict):
        raise VerdictError("Playwright report has no stats block")

    def count(name: str) -> int:
        value = stats.get(name, 0)
        if not isinstance(value, int) or value < 0:
            raise VerdictError(f"Playwright stats.{name} is not a non-negative integer")
        return value

    verdict = PlaywrightVerdict(
        passed=count("expected"),
        unexpected=count("unexpected"),
        skipped=count("skipped"),
        flaky=count("flaky"),
        required_specs=tuple(required_specs),
    )
    if verdict.passed == 0:
        raise VerdictError(
            "Playwright reported no passing tests; a zero-test browser phase is not acceptance"
        )
    if verdict.unexpected:
        raise VerdictError(f"Playwright reported {verdict.unexpected} unexpected result(s)")
    if verdict.skipped:
        raise VerdictError(
            f"Playwright skipped {verdict.skipped} test(s); mandatory browser coverage must not be skipped"
        )
    if verdict.flaky:
        raise VerdictError(
            f"Playwright reported {verdict.flaky} flaky test(s); re-run before recording a verdict"
        )
    if verdict.required_specs:
        serialized = json.dumps(report)
        missing = [spec for spec in verdict.required_specs if spec not in serialized]
        if missing:
            raise VerdictError(
                "Playwright report does not include mandatory spec(s): " + ", ".join(missing)
            )
    return verdict


def load_playwright_report(path: str | Path) -> dict:
    report_path = Path(path)
    if not report_path.is_file():
        raise VerdictError(f"Missing Playwright JSON report at {report_path}")
    raw = report_path.read_text(encoding="utf-8")
    if not raw.strip():
        raise VerdictError(f"Playwright JSON report at {report_path} is empty")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VerdictError(f"Playwright JSON report at {report_path} is not valid JSON") from exc


def pytest_accounting(summary_text: str) -> dict[str, int]:
    """Parse the pytest summary line into counts (no report, no verdict)."""
    import re

    counts = {"passed": 0, "skipped": 0, "failed": 0, "errors": 0}
    for key, pattern in (
        ("passed", r"(\d+) passed"),
        ("skipped", r"(\d+) skipped"),
        ("failed", r"(\d+) failed"),
        ("errors", r"(\d+) error"),
    ):
        match = re.search(pattern, summary_text)
        if match:
            counts[key] = int(match.group(1))
    return counts


def require_pytest_complete(label: str, summary_text: str) -> dict[str, int]:
    """Refuse a cohort that passed nothing or skipped/failed anything."""
    counts = pytest_accounting(summary_text)
    if counts["passed"] <= 0:
        raise VerdictError(f"[{label}] reported no passing tests; this is not acceptance evidence")
    if counts["skipped"] or counts["failed"] or counts["errors"]:
        raise VerdictError(
            f"[{label}] must not skip or fail: passed={counts['passed']} "
            f"skipped={counts['skipped']} failed={counts['failed']} errors={counts['errors']}"
        )
    return counts


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Refuse or accept a browser verdict")
    parser.add_argument("--playwright", required=True, help="Path to playwright-report.json")
    parser.add_argument(
        "--required-spec",
        action="append",
        default=[],
        help="Spec file that must appear in the report (repeatable)",
    )
    parser.add_argument(
        "--pytest-inventory",
        default="",
        help="File of collected pytest node ids (one per line)",
    )
    parser.add_argument(
        "--pytest-executed",
        default="",
        help="File of executed pytest node ids (one per line)",
    )
    parser.add_argument("--receipts-dir", default="", help="Run evidence directory")
    parser.add_argument("--candidate", default="", help="Expected candidate SHA")
    parser.add_argument("--run-id", default="", help="Expected acceptance run id")
    args = parser.parse_args(argv)

    try:
        report = load_playwright_report(args.playwright)
        verdict = playwright_verdict(report, required_specs=args.required_spec)
        if args.required_spec:
            verify_playwright_inventory(report, required_specs=args.required_spec)
        if args.pytest_inventory:
            collected = Path(args.pytest_inventory).read_text(encoding="utf-8").splitlines()
            verify_pytest_inventory(collected)
            if args.pytest_executed:
                executed = Path(args.pytest_executed).read_text(encoding="utf-8").splitlines()
                reconcile_pytest_ids(collected, executed)
        if args.receipts_dir:
            if not args.candidate or not args.run_id:
                raise VerdictError(
                    "Receipt verification requires --candidate and --run-id"
                )
            require_receipts(
                args.receipts_dir, candidate_sha=args.candidate, run_id=args.run_id
            )
    except VerdictError as exc:
        print(f"ACCEPTANCE VERDICT REFUSED: {exc}", file=sys.stderr)
        return 1
    print(
        f"BROWSER VERDICT: passed={verdict.passed} unexpected={verdict.unexpected} "
        f"skipped={verdict.skipped} flaky={verdict.flaky}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


# --- mandatory inventory and evidence receipts -----------------------------
#
# A positive test count proves nothing about *which* tests ran. These functions
# bind the frozen mandatory inventory to the exact candidate and refuse a verdict
# when a required identifier is absent, a report is malformed, or a required
# receipt is missing, unreadable or belongs to another run/candidate.

#: Trees/specs that must contribute executed tests to a complete verdict.
MANDATORY_PYTEST_ID_PREFIXES: tuple[str, ...] = (
    "tests/",
    "tests/integration/",
    "tests/integration_recovered/",
)

def reconcile_pytest_ids(
    expected_ids: Iterable[str], executed_ids: Iterable[str]
) -> int:
    """Every mandatory (collected) test id must appear in the executed report.

    A tree being present is not enough: an individual mandatory test that was
    deselected, skipped at collection or silently dropped must fail the verdict.
    """
    expected = {line.strip() for line in expected_ids if line and line.strip()}
    executed = {line.strip() for line in executed_ids if line and line.strip()}
    if not expected:
        raise VerdictError("Expected pytest inventory is empty; the inventory is unproven")
    missing = sorted(expected - executed)
    if missing:
        preview = ", ".join(missing[:5])
        raise VerdictError(
            f"{len(missing)} mandatory pytest test(s) were not executed: {preview}"
        )
    return len(expected)


#: Required non-pytest receipts, relative to the run evidence directory.
MANDATORY_RECEIPTS: tuple[str, ...] = (
    "runner.log",
    "summary.json",
    "playwright-report.json",
    "pytest-collected.txt",
)


def verify_pytest_inventory(
    collected_ids: Iterable[str], *, required_prefixes: Iterable[str] = MANDATORY_PYTEST_ID_PREFIXES
) -> int:
    """Refuse a run that omitted a mandatory test tree (even if it all passed)."""
    ids = [line.strip() for line in collected_ids if line and line.strip()]
    if not ids:
        raise VerdictError("No collected pytest identifiers; the inventory is unproven")
    missing = [
        prefix
        for prefix in required_prefixes
        if not any(item.startswith(prefix) for item in ids)
    ]
    if missing:
        raise VerdictError(
            "Mandatory pytest inventory is missing: " + ", ".join(sorted(missing))
        )
    return len(ids)


def verify_playwright_inventory(
    report: dict, *, required_specs: Iterable[str], required_projects: Iterable[str] = ("chromium",)
) -> int:
    """Refuse a browser run that skipped a mandatory spec or project."""
    serialized = json.dumps(report)
    missing_specs = [spec for spec in required_specs if spec not in serialized]
    if missing_specs:
        raise VerdictError(
            "Mandatory browser spec(s) not executed: " + ", ".join(sorted(missing_specs))
        )
    missing_projects = [
        name for name in required_projects if f'"{name}"' not in serialized
    ]
    if missing_projects:
        raise VerdictError(
            "Mandatory browser project(s) not executed: " + ", ".join(sorted(missing_projects))
        )
    return len(list(required_specs))


def require_receipts(
    directory: str | Path,
    *,
    candidate_sha: str,
    run_id: str,
    required: Iterable[str] = MANDATORY_RECEIPTS,
) -> list[str]:
    """Every stage must leave evidence that belongs to this run and candidate."""
    base = Path(directory)
    if not base.is_dir():
        raise VerdictError(f"Evidence directory is missing: {base}")
    missing = [name for name in required if not (base / name).is_file()]
    if missing:
        raise VerdictError("Missing mandatory evidence receipt(s): " + ", ".join(sorted(missing)))
    summary = base / "summary.json"
    raw = summary.read_text(encoding="utf-8")
    if not raw.strip():
        raise VerdictError("summary.json is empty")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VerdictError("summary.json is not valid JSON") from exc
    candidate = (payload.get("candidate") or {}).get("head_sha")
    if candidate != candidate_sha:
        raise VerdictError(
            f"Evidence belongs to candidate {candidate!r}, not {candidate_sha!r}"
        )
    recorded_run = payload.get("run_id")
    if recorded_run != run_id:
        raise VerdictError(
            f"Evidence belongs to run {recorded_run!r}, not {run_id!r}"
        )
    verdict = payload.get("verdict")
    if verdict != "complete":
        raise VerdictError(f"Evidence verdict is {verdict!r}, not 'complete'")
    return sorted(required)
