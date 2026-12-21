"""Negative controls for the acceptance verdict (Kevin's launcher refusal).

Every case here is a way a run could look successful while the mandatory
evidence is incomplete. Each one must be refused.
"""
from __future__ import annotations

import json

import pytest
from app.testing.acceptance_verdict import (
    VerdictError,
    load_playwright_report,
    playwright_verdict,
    pytest_accounting,
    require_pytest_complete,
)

SPECS = ("editor.spec.ts", "library.spec.ts")


def _report(**stats) -> dict:
    base = {"expected": 12, "unexpected": 0, "skipped": 0, "flaky": 0}
    base.update(stats)
    return {
        "stats": base,
        "suites": [{"title": "editor.spec.ts"}, {"title": "library.spec.ts"}],
    }


def test_a_complete_browser_report_is_accepted():
    verdict = playwright_verdict(_report(), required_specs=SPECS)
    assert verdict.complete is True
    assert verdict.passed == 12


@pytest.mark.parametrize(
    ("stats", "reason"),
    [
        ({"expected": 0}, "no passing tests"),
        ({"skipped": 1}, "must not be skipped"),
        ({"flaky": 1}, "flaky"),
        ({"unexpected": 1}, "unexpected"),
    ],
)
def test_incomplete_browser_evidence_is_refused(stats, reason):
    with pytest.raises(VerdictError) as raised:
        playwright_verdict(_report(**stats), required_specs=SPECS)
    assert reason in str(raised.value)


def test_a_missing_mandatory_spec_is_refused():
    report = _report()
    report["suites"] = [{"title": "editor.spec.ts"}]
    with pytest.raises(VerdictError) as raised:
        playwright_verdict(report, required_specs=SPECS)
    assert "library.spec.ts" in str(raised.value)


def test_a_report_without_stats_is_refused():
    with pytest.raises(VerdictError):
        playwright_verdict({"suites": []}, required_specs=SPECS)


def test_a_missing_or_empty_report_is_refused(tmp_path):
    with pytest.raises(VerdictError):
        load_playwright_report(tmp_path / "absent.json")
    empty = tmp_path / "empty.json"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(VerdictError):
        load_playwright_report(empty)


def test_an_unreadable_report_is_refused(tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(VerdictError):
        load_playwright_report(broken)


def test_pytest_summary_counts_are_parsed_exactly():
    assert pytest_accounting("712 passed, 6 skipped in 7.07s") == {
        "passed": 712,
        "skipped": 6,
        "failed": 0,
        "errors": 0,
    }
    assert pytest_accounting("1 failed, 2 passed")["failed"] == 1


@pytest.mark.parametrize(
    "summary",
    [
        "no tests ran in 0.02s",
        "5 skipped in 1.00s",
        "3 passed, 1 failed in 2.00s",
        "3 passed, 1 error in 2.00s",
    ],
)
def test_incomplete_pytest_cohorts_are_refused(summary):
    with pytest.raises(VerdictError):
        require_pytest_complete("cohort", summary)


def test_a_complete_pytest_cohort_is_accepted():
    assert require_pytest_complete("cohort", "712 passed in 7.07s")["passed"] == 712


def test_the_cli_refuses_a_zero_test_report(tmp_path, capsys):
    from app.testing.acceptance_verdict import main

    report = tmp_path / "report.json"
    report.write_text(json.dumps(_report(expected=0)), encoding="utf-8")
    assert main(["--playwright", str(report), "--required-spec", "editor.spec.ts"]) == 1
    assert "REFUSED" in capsys.readouterr().err


def test_the_cli_accepts_a_complete_report(tmp_path):
    from app.testing.acceptance_verdict import main

    report = tmp_path / "report.json"
    report.write_text(json.dumps(_report()), encoding="utf-8")
    assert (
        main(
            [
                "--playwright",
                str(report),
                "--required-spec",
                "editor.spec.ts",
                "--required-spec",
                "library.spec.ts",
            ]
        )
        == 0
    )
