#!/usr/bin/env python3
"""Negative controls for the Trivy gate (no Trivy binary required)."""
from __future__ import annotations

import datetime
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
GATE = HERE / "check-trivy-report.py"
TODAY = datetime.date(2026, 12, 21)
CLEAN = {"Results": []}
BLOCKING = {
    "Results": [
        {"Target": "main.tf", "Misconfigurations": [{"ID": "AWS-0001", "Title": "bad", "Severity": "HIGH", "Target": "main.tf"}]}
    ]
}
IGNORE_OK = {"misconfigurations": [{"id": "AWS-0132", "expiry": "2027-03-31", "statement": "reviewed"}]}
IGNORE_EXPIRED = {"misconfigurations": [{"id": "AWS-0132", "expiry": "2026-06-30", "statement": "reviewed"}]}
IGNORE_UNDATED = {"misconfigurations": [{"id": "AWS-0132", "statement": "reviewed"}]}

CASES = [
    ("clean scan passes", 0, CLEAN, IGNORE_OK, 0),
    ("blocking finding fails", 0, BLOCKING, IGNORE_OK, 1),
    ("scanner execution failure (exit 2) fails", 2, CLEAN, IGNORE_OK, 1),
    ("exit 1 with no parsed findings fails as inconsistent", 1, CLEAN, IGNORE_OK, 1),
    ("missing report fails", 0, None, IGNORE_OK, 1),
    ("malformed report fails", 0, "not-json", IGNORE_OK, 1),
    ("incomplete report fails", 0, {"Other": 1}, IGNORE_OK, 1),
    ("expired exception fails", 0, CLEAN, IGNORE_EXPIRED, 1),
    ("undated exception fails", 0, CLEAN, IGNORE_UNDATED, 1),
]


def run(exit_code, report, ignore) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp)
        report_path = tmp_path / "report.json"
        if report is None:
            pass
        elif isinstance(report, str):
            report_path.write_text(report, encoding="utf-8")
        else:
            report_path.write_text(json.dumps(report), encoding="utf-8")
        ignore_path = tmp_path / "ignore.yaml"
        ignore_path.write_text(json.dumps(ignore), encoding="utf-8")  # JSON is valid YAML
        proc = subprocess.run(
            [sys.executable, str(GATE), "--report", str(report_path),
             "--ignore", str(ignore_path), "--exit-code", str(exit_code)],
            capture_output=True, text=True,
        )
        return proc.returncode


def main() -> int:
    failures = 0
    for description, exit_code, report, ignore, expected in CASES:
        actual = run(exit_code, report, ignore)
        ok = actual == expected
        print(f"{'PASS' if ok else 'FAIL'}  {description} (exit {actual}, expected {expected})")
        failures += 0 if ok else 1
    print(f"\n{len(CASES) - failures} passed, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
