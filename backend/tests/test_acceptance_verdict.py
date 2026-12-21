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
        "config": {"projects": [{"name": "chromium"}]},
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


# --- mandatory inventory + receipt refusals ---------------------------------

from app.testing.acceptance_verdict import (  # noqa: E402
    require_receipts,
    verify_playwright_inventory,
    verify_pytest_inventory,
)


def test_a_run_that_omitted_a_mandatory_pytest_tree_is_refused():
    executed = ["tests/test_a.py::test_one", "tests/test_b.py::test_two"]
    assert verify_pytest_inventory(executed, required_prefixes=("tests/",)) == 2
    with pytest.raises(VerdictError) as raised:
        verify_pytest_inventory(
            executed,
            required_prefixes=("tests/test_a.py", "tests/integration/"),
        )
    assert "tests/integration/" in str(raised.value)


def test_an_empty_pytest_inventory_is_refused():
    with pytest.raises(VerdictError):
        verify_pytest_inventory([])


def test_a_browser_run_without_a_required_project_is_refused():
    report = _report()
    report["config"] = {"projects": [{"name": "chromium"}]}
    assert verify_playwright_inventory(
        report, required_specs=SPECS, required_projects=("chromium",)
    ) == 2
    with pytest.raises(VerdictError):
        verify_playwright_inventory(
            report, required_specs=SPECS, required_projects=("chromium", "mobile-safari")
        )


def _write_receipts(tmp_path, *, sha="a" * 40, run_id="run-1", verdict="complete"):
    for name in ("runner.log", "playwright-report.json", "pytest-collected.txt"):
        (tmp_path / name).write_text("evidence", encoding="utf-8")
    (tmp_path / "summary.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "candidate": {"head_sha": sha},
                "verdict": verdict,
            }
        ),
        encoding="utf-8",
    )


def test_complete_receipts_for_this_candidate_and_run_are_accepted(tmp_path):
    _write_receipts(tmp_path)
    assert require_receipts(
        tmp_path, candidate_sha="a" * 40, run_id="run-1"
    ) == ["playwright-report.json", "pytest-collected.txt", "runner.log", "summary.json"]


def test_a_missing_receipt_is_refused(tmp_path):
    _write_receipts(tmp_path)
    (tmp_path / "runner.log").unlink()
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha="a" * 40, run_id="run-1")
    assert "runner.log" in str(raised.value)


def test_a_receipt_from_another_candidate_is_refused(tmp_path):
    _write_receipts(tmp_path, sha="b" * 40)
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha="a" * 40, run_id="run-1")
    assert "candidate" in str(raised.value)


def test_a_receipt_from_another_run_is_refused(tmp_path):
    _write_receipts(tmp_path, run_id="run-2")
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha="a" * 40, run_id="run-1")
    assert "run" in str(raised.value)


def test_a_malformed_summary_receipt_is_refused(tmp_path):
    _write_receipts(tmp_path)
    (tmp_path / "summary.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(VerdictError):
        require_receipts(tmp_path, candidate_sha="a" * 40, run_id="run-1")


def test_a_partial_verdict_receipt_is_refused(tmp_path):
    _write_receipts(tmp_path, verdict="partial")
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha="a" * 40, run_id="run-1")
    assert "partial" in str(raised.value)


def test_an_individual_omitted_pytest_id_is_refused():
    from app.testing.acceptance_verdict import reconcile_pytest_ids

    expected = ["tests/test_a.py::test_1", "tests/test_a.py::test_2"]
    assert reconcile_pytest_ids(expected, ["tests/test_a.py::test_1", "tests/test_a.py::test_2"]) == 2
    with pytest.raises(VerdictError) as raised:
        reconcile_pytest_ids(expected, ["tests/test_a.py::test_1"])
    assert "test_2" in str(raised.value)
    with pytest.raises(VerdictError):
        reconcile_pytest_ids([], [])


def test_the_module_entry_point_runs_inventory_and_receipt_checks(tmp_path):
    """`python -m app.testing.acceptance_verdict` must reach every check.

    The launcher calls the module this way. Moving the `__main__` guard ahead
    of the inventory/receipt definitions made every launcher invocation fail
    with a NameError even though importing the module passed all unit tests.
    """
    import subprocess
    import sys
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[1]
    (tmp_path / "playwright-report.json").write_text(
        json.dumps(_report()), encoding="utf-8"
    )
    collected = [
        "tests/test_a.py::test_1",
        "tests/test_a.py::test_2",
        "tests/integration/test_x.py::test_3",
        "tests/integration_recovered/test_y.py::test_4",
    ]
    (tmp_path / "pytest-collected.txt").write_text(
        "\n".join(collected) + "\n", encoding="utf-8"
    )
    executed = tmp_path / "pytest-executed.txt"
    executed.write_text("\n".join(collected) + "\n", encoding="utf-8")
    (tmp_path / "runner.log").write_text("evidence", encoding="utf-8")
    (tmp_path / "summary.json").write_text(
        json.dumps(
            {
                "run_id": "run-1",
                "candidate": {"head_sha": "a" * 40},
                "verdict": "complete",
            }
        ),
        encoding="utf-8",
    )
    args = [
        sys.executable,
        "-m",
        "app.testing.acceptance_verdict",
        "--playwright",
        str(tmp_path / "playwright-report.json"),
        "--required-spec",
        "editor.spec.ts",
        "--required-spec",
        "library.spec.ts",
        "--pytest-inventory",
        str(tmp_path / "pytest-collected.txt"),
        "--pytest-executed",
        str(executed),
        "--receipts-dir",
        str(tmp_path),
        "--candidate",
        "a" * 40,
        "--run-id",
        "run-1",
    ]
    completed = subprocess.run(args, cwd=backend_dir, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    assert "BROWSER VERDICT" in completed.stdout

    executed.write_text("tests/test_a.py::test_1\n", encoding="utf-8")
    refused = subprocess.run(args, cwd=backend_dir, capture_output=True, text=True)
    assert refused.returncode == 1
    assert "not executed" in refused.stderr
