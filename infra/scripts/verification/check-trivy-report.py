#!/usr/bin/env python3
"""Trivy gate: distinguish a clean scan from a scanner failure.

Three outcomes must never be confused:
  * the scan ran and produced no blocking findings  -> pass
  * the scan ran and produced blocking findings     -> fail
  * the scan failed / wrote no report / wrote junk  -> fail (never "green")

An expired or undated exception also fails, so an accepted risk cannot become
permanent by silence.
"""
from __future__ import annotations

import datetime
import json
import sys

BLOCKING = {"HIGH", "CRITICAL"}


def check(
    *,
    exit_code: int,
    report_path: str,
    ignore_path: str,
    today: datetime.date | None = None,
) -> list[str]:
    """Return the list of blocking reasons (empty means the gate passes)."""
    today = today or datetime.date.today()
    reasons: list[str] = []

    if exit_code not in (0, 1):
        # Only 0 (clean) and 1 (findings present) are normal Trivy outcomes.
        # Anything else is a scanner failure and must never read as a pass.
        reasons.append(f"scanner execution failure (exit {exit_code})")

    try:
        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
    except FileNotFoundError:
        reasons.append("scan report is missing")
        return reasons
    except json.JSONDecodeError:
        reasons.append("scan report is malformed JSON")
        return reasons

    if not isinstance(report, dict) or "Results" not in report:
        reasons.append("scan report has no Results section (incomplete report)")
        return reasons

    findings = [
        finding
        for result in (report.get("Results") or [])
        for finding in (result.get("Misconfigurations") or [])
        if finding.get("Severity") in BLOCKING
    ]
    if exit_code == 1 and not findings:
        # Trivy reported findings but the parsed report contains none: the result
        # is inconsistent, so it cannot be trusted as clean.
        reasons.append("scanner reported findings (exit 1) but the report contains none")

    for finding in findings:
        reasons.append(
            f"blocking finding {finding.get('ID')} {finding.get('Title')} ({finding.get('Target')})"
        )

    import yaml  # type: ignore[import-not-found]

    with open(ignore_path, encoding="utf-8") as handle:
        exceptions = (yaml.safe_load(handle) or {}).get("misconfigurations") or []
    for entry in exceptions:
        expiry = entry.get("expiry")
        if not expiry:
            reasons.append(f"exception {entry.get('id')} has no expiry")
            continue
        try:
            expiry_date = (
                expiry if isinstance(expiry, datetime.date) else datetime.date.fromisoformat(str(expiry))
            )
        except ValueError:
            reasons.append(f"exception {entry.get('id')} has an unparseable expiry {expiry!r}")
            continue
        if expiry_date < today:
            reasons.append(f"exception {entry.get('id')} expired {expiry_date.isoformat()}")
    return reasons


def main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--ignore", required=True)
    parser.add_argument("--exit-code", type=int, required=True)
    args = parser.parse_args(argv)
    reasons = check(
        exit_code=args.exit_code, report_path=args.report, ignore_path=args.ignore
    )
    if reasons:
        print("TRIVY GATE FAILED:", file=sys.stderr)
        for reason in reasons:
            print(f"  {reason}", file=sys.stderr)
        return 1
    print("TRIVY GATE OK: scan executed, no blocking findings, all exceptions valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
