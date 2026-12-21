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
    args = parser.parse_args(argv)

    try:
        verdict = playwright_verdict(
            load_playwright_report(args.playwright), required_specs=args.required_spec
        )
    except VerdictError as exc:
        print(f"BROWSER VERDICT REFUSED: {exc}", file=sys.stderr)
        return 1
    print(
        f"BROWSER VERDICT: passed={verdict.passed} unexpected={verdict.unexpected} "
        f"skipped={verdict.skipped} flaky={verdict.flaky}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
