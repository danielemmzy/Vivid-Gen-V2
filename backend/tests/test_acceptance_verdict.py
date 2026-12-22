"""Negative controls for the acceptance verdict (Kevin's launcher refusal).

Every case here is a way a run could look successful while the mandatory
evidence is incomplete. Each one must be refused.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.testing.acceptance_verdict import (
    MANDATORY_PLAYWRIGHT_TESTS,
    MANDATORY_STAGE_RECEIPTS,
    VerdictError,
    load_playwright_report,
    load_pytest_results,
    merge_pytest_results,
    playwright_verdict,
    publish_complete_receipt,
    pytest_accounting,
    reconcile_pytest_ids,
    reconcile_pytest_results,
    require_pytest_complete,
    require_receipts,
    verify_playwright_inventory,
    verify_pytest_result_identity,
    verify_pytest_inventory,
    write_staging_receipt,
)

SPECS = ("editor.spec.ts", "library.spec.ts")
SHA = "a" * 40
RUN_ID = "run-1"


def _mandatory_suites() -> list[dict]:
    suites = []
    for spec, titles in MANDATORY_PLAYWRIGHT_TESTS.items():
        specs = [
            {
                "title": title,
                "file": spec,
                "ok": True,
                "tests": [
                    {
                        "projectName": "chromium",
                        "status": "expected",
                        "results": [{"status": "passed"}],
                    }
                ],
            }
            for title in titles
        ]
        suites.append({"title": spec, "file": spec, "specs": specs})
    return suites


def _report(**stats) -> dict:
    base = {"expected": 12, "unexpected": 0, "skipped": 0, "flaky": 0}
    base.update(stats)
    return {
        "stats": base,
        "suites": _mandatory_suites(),
        "config": {"projects": [{"name": "chromium"}]},
    }


STAGE_BOUND_ARTIFACTS = {
    "backend-tests": (
        "pytest-collected.txt",
        "pytest-results-recovered.json",
        "pytest-results-unit.json",
    ),
    "browser": ("playwright-report.json",),
}


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_pytest_results(
    path: Path,
    outcomes: dict[str, str],
    *,
    sha: str = SHA,
    run_id: str = RUN_ID,
) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "candidate_sha": sha,
                "run_id": run_id,
                "exitstatus": 0,
                "collection_errors": [],
                "tests": [
                    {"nodeid": nodeid, "outcome": outcome}
                    for nodeid, outcome in outcomes.items()
                ],
            }
        ),
        encoding="utf-8",
    )


def _write_run_identity(
    directory: Path,
    *,
    sha: str = SHA,
    run_id: str = RUN_ID,
) -> None:
    (directory / "run-identity.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "run_id": run_id,
                "evidence_directory": str(directory),
                "candidate_sha": sha,
            }
        ),
        encoding="utf-8",
    )


def _write_stage_receipts(
    directory: Path,
    *,
    sha: str = SHA,
    run_id: str = RUN_ID,
    status: str = "passed",
    stages=MANDATORY_STAGE_RECEIPTS,
) -> None:
    for stage in stages:
        artifacts = {}
        for name in STAGE_BOUND_ARTIFACTS.get(stage, ()):
            artifact_path = directory / name
            if artifact_path.is_file():
                artifacts[name] = _file_sha256(artifact_path)
        (directory / f"stage-{stage}.json").write_text(
            json.dumps(
                {
                    "receipt_type": "stage",
                    "stage": stage,
                    "candidate_sha": sha,
                    "run_id": run_id,
                    "status": status,
                    "artifacts": artifacts,
                }
            ),
            encoding="utf-8",
        )


def _summary(sha: str = SHA, run_id: str = RUN_ID, verdict: str = "complete", status: str = "passed"):
    return {
        "status": status,
        "run_id": run_id,
        "candidate": {"head_sha": sha},
        "verdict": verdict,
        "mandatory_complete": status == "passed",
    }


def _write_receipts(
    tmp_path: Path,
    *,
    sha: str = SHA,
    run_id: str = RUN_ID,
    verdict: str = "complete",
    status: str = "passed",
    summary_name: str = "summary.json",
) -> None:
    for name in (
        "runner.log",
        "playwright-report.json",
        "pytest-collected.txt",
        "pytest-results-recovered.json",
        "pytest-results-unit.json",
    ):
        (tmp_path / name).write_text("evidence", encoding="utf-8")
    _write_run_identity(tmp_path, sha=sha, run_id=run_id)
    (tmp_path / summary_name).write_text(
        json.dumps(_summary(sha, run_id, verdict, status)), encoding="utf-8"
    )
    _write_stage_receipts(tmp_path, sha=sha, run_id=run_id, status="passed")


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
    report["suites"] = [
        suite for suite in report["suites"] if suite["title"] != "library.spec.ts"
    ]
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
    assert (
        verify_playwright_inventory(report, required_specs=SPECS, required_projects=("chromium",))
        == 17
    )
    with pytest.raises(VerdictError):
        verify_playwright_inventory(
            report, required_specs=SPECS, required_projects=("chromium", "mobile-safari")
        )


def test_a_missing_mandatory_browser_test_is_refused():
    report = _report()
    editor = next(suite for suite in report["suites"] if suite["title"] == "editor.spec.ts")
    editor["specs"] = editor["specs"][1:]
    with pytest.raises(VerdictError) as raised:
        verify_playwright_inventory(report, required_specs=SPECS)
    assert "overview is default" in str(raised.value)


@pytest.mark.parametrize("status", ["skipped", "unexpected", "flaky"])
def test_a_non_passing_mandatory_browser_test_is_refused(status):
    report = _report()
    editor = next(suite for suite in report["suites"] if suite["title"] == "editor.spec.ts")
    test = editor["specs"][0]["tests"][0]
    test["status"] = status
    test["results"] = [{"status": "skipped" if status == "skipped" else "failed"}]
    with pytest.raises(VerdictError) as raised:
        verify_playwright_inventory(report, required_specs=SPECS)
    assert "did not pass" in str(raised.value)


@pytest.mark.parametrize("outcome", ["skipped", "xfailed", "xpassed", "failed", "error"])
def test_non_passing_structured_pytest_results_are_refused(outcome):
    expected = ["tests/test_a.py::test_1", "tests/test_a.py::test_2"]
    results = {expected[0]: "passed", expected[1]: outcome}
    with pytest.raises(VerdictError) as raised:
        reconcile_pytest_results(expected, results)
    assert outcome in str(raised.value)


def test_a_missing_or_extra_structured_pytest_result_is_refused():
    expected = ["tests/test_a.py::test_1", "tests/test_a.py::test_2"]
    with pytest.raises(VerdictError) as raised:
        reconcile_pytest_results(expected, {expected[0]: "passed"})
    assert "no structured result" in str(raised.value)
    with pytest.raises(VerdictError) as raised:
        reconcile_pytest_results(
            expected,
            {expected[0]: "passed", expected[1]: "passed", "tests/test_b.py::test_3": "passed"},
        )
    assert "outside the mandatory inventory" in str(raised.value)
    assert reconcile_pytest_results(expected, {item: "passed" for item in expected}) == 2


def test_malformed_structured_pytest_results_are_refused(tmp_path):
    bad_schema = tmp_path / "bad-schema.json"
    bad_schema.write_text(json.dumps({"schema_version": 2, "tests": []}), encoding="utf-8")
    with pytest.raises(VerdictError):
        load_pytest_results(bad_schema)
    unknown = tmp_path / "unknown.json"
    unknown.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "exitstatus": 0,
                "collection_errors": [],
                "tests": [{"nodeid": "x", "outcome": "weird"}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(VerdictError):
        load_pytest_results(unknown)
    failed_exit = tmp_path / "failed-exit.json"
    failed_exit.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "exitstatus": 1,
                "collection_errors": [],
                "tests": [{"nodeid": "x", "outcome": "passed"}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(VerdictError):
        load_pytest_results(failed_exit)
    empty = tmp_path / "empty.json"
    empty.write_text(
        json.dumps(
            {"schema_version": 1, "exitstatus": 0, "collection_errors": [], "tests": []}
        ),
        encoding="utf-8",
    )
    with pytest.raises(VerdictError):
        load_pytest_results(empty)


def test_merged_structured_results_keep_a_non_pass_duplicate(tmp_path):
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    _write_pytest_results(first, {"tests/a.py::test_1": "passed", "tests/a.py::test_2": "passed"})
    _write_pytest_results(second, {"tests/a.py::test_1": "skipped", "tests/a.py::test_2": "passed"})
    merged = merge_pytest_results([first, second])
    assert merged["tests/a.py::test_1"] == "skipped"
    assert merged["tests/a.py::test_2"] == "passed"


def test_complete_receipts_for_this_candidate_and_run_are_accepted(tmp_path):
    _write_receipts(tmp_path)
    accepted = require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "playwright-report.json" in accepted
    assert "pytest-results-recovered.json" in accepted
    assert "stage-cleanup.json" in accepted


def test_a_missing_receipt_is_refused(tmp_path):
    _write_receipts(tmp_path)
    (tmp_path / "runner.log").unlink()
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "runner.log" in str(raised.value)


def test_a_receipt_from_another_candidate_is_refused(tmp_path):
    _write_receipts(tmp_path, sha="b" * 40)
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "candidate" in str(raised.value)


def test_a_receipt_from_another_run_is_refused(tmp_path):
    _write_receipts(tmp_path, run_id="run-2")
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "run" in str(raised.value)


def test_a_malformed_summary_receipt_is_refused(tmp_path):
    _write_receipts(tmp_path)
    (tmp_path / "summary.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(VerdictError):
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)


def test_a_partial_verdict_receipt_is_refused(tmp_path):
    _write_receipts(tmp_path, verdict="partial")
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "partial" in str(raised.value)


def test_a_missing_stage_receipt_is_refused(tmp_path):
    _write_receipts(tmp_path)
    (tmp_path / "stage-migrations.json").unlink()
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "stage-migrations.json" in str(raised.value)


def test_a_stage_receipt_from_another_candidate_or_run_is_refused(tmp_path):
    _write_receipts(tmp_path)
    (tmp_path / "stage-browser.json").write_text(
        json.dumps(
            {
                "receipt_type": "stage",
                "stage": "browser",
                "candidate_sha": "b" * 40,
                "run_id": RUN_ID,
                "status": "passed",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "candidate" in str(raised.value)
    _write_stage_receipts(tmp_path)
    (tmp_path / "stage-runtime.json").write_text(
        json.dumps(
            {
                "receipt_type": "stage",
                "stage": "runtime",
                "candidate_sha": SHA,
                "run_id": "other-run",
                "status": "passed",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "run" in str(raised.value)


def test_a_failed_stage_receipt_is_refused(tmp_path):
    _write_receipts(tmp_path)
    (tmp_path / "stage-cleanup.json").write_text(
        json.dumps(
            {
                "receipt_type": "stage",
                "stage": "cleanup",
                "candidate_sha": SHA,
                "run_id": RUN_ID,
                "status": "failed",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "status" in str(raised.value)


def test_an_individual_omitted_pytest_id_is_refused():
    expected = ["tests/test_a.py::test_1", "tests/test_a.py::test_2"]
    assert reconcile_pytest_ids(expected, ["tests/test_a.py::test_1", "tests/test_a.py::test_2"]) == 2
    with pytest.raises(VerdictError) as raised:
        reconcile_pytest_ids(expected, ["tests/test_a.py::test_1"])
    assert "test_2" in str(raised.value)
    with pytest.raises(VerdictError):
        reconcile_pytest_ids([], [])


# --- receipt publication ------------------------------------------------------


def test_an_interrupted_run_never_leaves_a_final_complete_summary(tmp_path):
    _write_staging_receipt_state(tmp_path)
    # The staging receipt exists, but no publish happened: no final summary.
    assert (tmp_path / "summary.staging.json").is_file()
    assert not (tmp_path / "summary.json").exists()


def _write_staging_receipt_state(tmp_path: Path) -> None:
    for name in (
        "runner.log",
        "playwright-report.json",
        "pytest-collected.txt",
        "pytest-results-recovered.json",
        "pytest-results-unit.json",
    ):
        (tmp_path / name).write_text(f"evidence-{name}", encoding="utf-8")
    _write_run_identity(tmp_path)
    _write_stage_receipts(tmp_path)
    write_staging_receipt(tmp_path, _summary())


def test_complete_staging_receipt_is_published_atomically(tmp_path):
    _write_staging_receipt_state(tmp_path)
    require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID, summary_name="summary.staging.json")
    final = publish_complete_receipt(tmp_path)
    assert final == tmp_path / "summary.json"
    assert final.is_file()
    assert not (tmp_path / "summary.staging.json").exists()
    assert json.loads(final.read_text(encoding="utf-8"))["verdict"] == "complete"


def test_validation_failure_never_publishes_a_final_summary(tmp_path):
    _write_staging_receipt_state(tmp_path)
    (tmp_path / "stage-browser.json").unlink()
    with pytest.raises(VerdictError):
        require_receipts(
            tmp_path, candidate_sha=SHA, run_id=RUN_ID, summary_name="summary.staging.json"
        )
    assert not (tmp_path / "summary.json").exists()
    assert (tmp_path / "summary.staging.json").is_file()


def test_evidence_write_failure_never_creates_a_final_summary(tmp_path, monkeypatch):
    _write_staging_receipt_state(tmp_path)

    def fail_replace(src, dst):
        raise OSError("simulated publish failure")

    monkeypatch.setattr("app.testing.acceptance_verdict.os.replace", fail_replace)
    with pytest.raises(OSError):
        publish_complete_receipt(tmp_path)
    assert not (tmp_path / "summary.json").exists()
    assert (tmp_path / "summary.staging.json").is_file()


def test_staging_write_failure_leaves_no_receipt(tmp_path, monkeypatch):
    def fail_replace(src, dst):
        raise OSError("simulated disk failure")

    monkeypatch.setattr("app.testing.acceptance_verdict.os.replace", fail_replace)
    with pytest.raises(OSError):
        write_staging_receipt(tmp_path, _summary())
    assert not (tmp_path / "summary.staging.json").exists()
    assert not (tmp_path / "summary.json").exists()


def test_staging_receipt_must_claim_a_complete_pass_to_publish(tmp_path):
    write_staging_receipt(tmp_path, _summary(verdict="partial", status="passed"))
    with pytest.raises(VerdictError):
        publish_complete_receipt(tmp_path)


def test_result_recorder_records_non_pass_outcomes(tmp_path):
    backend_dir = Path(__file__).resolve().parents[1]
    probe = tmp_path / "test_probe.py"
    probe.write_text(
        "import pytest\n"
        "def test_pass(): assert True\n"
        "def test_skip(): pytest.skip('skip')\n"
        "def test_fail(): assert False\n"
        "@pytest.mark.xfail(reason='expected')\n"
        "def test_xfail(): assert False\n"
        "@pytest.mark.xfail(reason='unexpected pass')\n"
        "def test_xpass(): assert True\n",
        encoding="utf-8",
    )
    import os

    results_path = tmp_path / "results.json"
    env = dict(os.environ)
    env["VIVIDGEN_PYTEST_RESULTS_JSON"] = str(results_path)
    env["VIVIDGEN_PYTEST_RUN_ID"] = RUN_ID
    env["VIVIDGEN_PYTEST_CANDIDATE_SHA"] = SHA
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "app.testing.pytest_result_recorder",
            "-q",
            str(probe),
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
    )
    assert completed.returncode != 0
    payload = json.loads(results_path.read_text(encoding="utf-8"))
    outcomes = {entry["nodeid"].split("::")[-1]: entry["outcome"] for entry in payload["tests"]}
    assert outcomes == {
        "test_pass": "passed",
        "test_skip": "skipped",
        "test_fail": "failed",
        "test_xfail": "xfailed",
        "test_xpass": "xpassed",
    }
    assert payload["run_id"] == RUN_ID
    assert payload["candidate_sha"] == SHA


def test_the_module_entry_point_runs_inventory_and_receipt_checks(tmp_path):
    """`python -m app.testing.acceptance_verdict` must reach every check.

    The launcher calls the module this way. Moving the `__main__` guard ahead
    of the inventory/receipt definitions made every launcher invocation fail
    with a NameError even though importing the module passed all unit tests.
    """
    backend_dir = Path(__file__).resolve().parents[1]
    report = tmp_path / "playwright-report.json"
    report.write_text(json.dumps(_report()), encoding="utf-8")
    collected = [
        "tests/test_a.py::test_1",
        "tests/test_a.py::test_2",
        "tests/integration/test_x.py::test_3",
        "tests/integration_recovered/test_y.py::test_4",
    ]
    (tmp_path / "pytest-collected.txt").write_text(
        "\n".join(collected) + "\n", encoding="utf-8"
    )
    recovered = tmp_path / "pytest-results-recovered.json"
    unit = tmp_path / "pytest-results-unit.json"
    _write_pytest_results(
        recovered,
        {
            collected[0]: "passed",
            collected[1]: "passed",
            collected[2]: "passed",
            collected[3]: "passed",
        },
    )
    _write_pytest_results(unit, {collected[0]: "passed"})
    (tmp_path / "runner.log").write_text("evidence", encoding="utf-8")
    _write_run_identity(tmp_path)
    (tmp_path / "summary.json").write_text(json.dumps(_summary()), encoding="utf-8")
    _write_stage_receipts(tmp_path)
    args = [
        sys.executable,
        "-m",
        "app.testing.acceptance_verdict",
        "--playwright",
        str(report),
        "--required-spec",
        "editor.spec.ts",
        "--required-spec",
        "library.spec.ts",
        "--pytest-inventory",
        str(tmp_path / "pytest-collected.txt"),
        "--pytest-results",
        str(recovered),
        "--pytest-results",
        str(unit),
        "--receipts-dir",
        str(tmp_path),
        "--candidate",
        SHA,
        "--run-id",
        RUN_ID,
    ]
    completed = subprocess.run(args, cwd=backend_dir, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    assert "BROWSER VERDICT" in completed.stdout

    _write_pytest_results(
        unit,
        {
            collected[0]: "passed",
            collected[1]: "skipped",
            collected[2]: "passed",
            collected[3]: "passed",
        },
    )
    refused = subprocess.run(args, cwd=backend_dir, capture_output=True, text=True)
    assert refused.returncode == 1
    assert "did not pass" in refused.stderr


def test_the_module_entry_point_publishes_only_after_validation(tmp_path):
    backend_dir = Path(__file__).resolve().parents[1]
    report = tmp_path / "playwright-report.json"
    report.write_text(json.dumps(_report()), encoding="utf-8")
    collected = [
        "tests/test_a.py::test_1",
        "tests/test_a.py::test_2",
        "tests/integration/test_x.py::test_3",
        "tests/integration_recovered/test_y.py::test_4",
    ]
    (tmp_path / "pytest-collected.txt").write_text("\n".join(collected) + "\n", encoding="utf-8")
    recovered = tmp_path / "pytest-results-recovered.json"
    unit = tmp_path / "pytest-results-unit.json"
    _write_pytest_results(recovered, {node: "passed" for node in collected})
    _write_pytest_results(unit, {collected[0]: "passed"})
    (tmp_path / "runner.log").write_text("evidence", encoding="utf-8")
    _write_run_identity(tmp_path)
    _write_stage_receipts(tmp_path)
    write_staging_receipt(tmp_path, _summary())
    base_args = [
        sys.executable,
        "-m",
        "app.testing.acceptance_verdict",
        "--playwright",
        str(report),
        "--required-spec",
        "editor.spec.ts",
        "--required-spec",
        "library.spec.ts",
        "--pytest-inventory",
        str(tmp_path / "pytest-collected.txt"),
        "--pytest-results",
        str(recovered),
        "--pytest-results",
        str(unit),
        "--receipts-dir",
        str(tmp_path),
        "--candidate",
        SHA,
        "--run-id",
        RUN_ID,
        "--publish-complete",
    ]
    refused = subprocess.run(base_args, cwd=backend_dir, capture_output=True, text=True)
    # staging summary claims complete, but stage receipts exist and all files
    # exist -> this is the positive control; verify publication removes staging.
    assert refused.returncode == 0, refused.stderr
    assert (tmp_path / "summary.json").is_file()
    assert not (tmp_path / "summary.staging.json").exists()

    (tmp_path / "summary.json").unlink()
    write_staging_receipt(tmp_path, _summary())
    (tmp_path / "stage-cleanup.json").unlink()
    denied = subprocess.run(base_args, cwd=backend_dir, capture_output=True, text=True)
    assert denied.returncode == 1
    assert "stage-cleanup.json" in denied.stderr
    assert not (tmp_path / "summary.json").exists()

# --- Kevin's evidence-integrity and cleanup-authority findings -----------------


def test_swapped_pytest_result_files_are_refused_and_block_publication(tmp_path):
    _write_staging_receipt_state(tmp_path)
    recovered = tmp_path / "pytest-results-recovered.json"
    unit = tmp_path / "pytest-results-unit.json"
    recovered_bytes = recovered.read_bytes()
    unit_bytes = unit.read_bytes()
    recovered.write_bytes(unit_bytes)
    unit.write_bytes(recovered_bytes)
    with pytest.raises(VerdictError) as raised:
        require_receipts(
            tmp_path,
            candidate_sha=SHA,
            run_id=RUN_ID,
            summary_name="summary.staging.json",
        )
    assert "hash mismatch" in str(raised.value)
    assert not (tmp_path / "summary.json").exists()


def test_substituted_playwright_report_is_refused(tmp_path):
    _write_receipts(tmp_path)
    (tmp_path / "playwright-report.json").write_text(
        json.dumps(_report(skipped=1)), encoding="utf-8"
    )
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "hash mismatch" in str(raised.value)


def test_stage_receipt_without_artifact_hashes_is_refused(tmp_path):
    _write_staging_receipt_state(tmp_path)
    backend = tmp_path / "stage-backend-tests.json"
    payload = json.loads(backend.read_text(encoding="utf-8"))
    payload.pop("artifacts")
    backend.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(VerdictError) as raised:
        require_receipts(
            tmp_path,
            candidate_sha=SHA,
            run_id=RUN_ID,
            summary_name="summary.staging.json",
        )
    assert "artifact hash binding" in str(raised.value)
    assert not (tmp_path / "summary.json").exists()


def test_stage_receipt_missing_a_required_artifact_binding_is_refused(tmp_path):
    _write_staging_receipt_state(tmp_path)
    browser = tmp_path / "stage-browser.json"
    payload = json.loads(browser.read_text(encoding="utf-8"))
    payload["artifacts"] = {}
    browser.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(VerdictError) as raised:
        require_receipts(
            tmp_path,
            candidate_sha=SHA,
            run_id=RUN_ID,
            summary_name="summary.staging.json",
        )
    assert "does not bind required artifact playwright-report.json" in str(raised.value)
    assert not (tmp_path / "summary.json").exists()


def test_failed_cleanup_receipt_after_docker_inspection_failure_blocks_publication(tmp_path):
    _write_staging_receipt_state(tmp_path)
    (tmp_path / "stage-cleanup.json").write_text(
        json.dumps(
            {
                "receipt_type": "stage",
                "stage": "cleanup",
                "candidate_sha": SHA,
                "run_id": RUN_ID,
                "status": "failed",
                "error": "Docker inventory failed; cannot interpret failure as resource absence",
                "artifacts": {},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(VerdictError) as raised:
        require_receipts(
            tmp_path,
            candidate_sha=SHA,
            run_id=RUN_ID,
            summary_name="summary.staging.json",
        )
    assert "status is 'failed'" in str(raised.value)
    assert not (tmp_path / "summary.json").exists()


def test_run_identity_receipt_from_another_run_is_refused(tmp_path):
    _write_receipts(tmp_path)
    identity = json.loads((tmp_path / "run-identity.json").read_text(encoding="utf-8"))
    identity["run_id"] = "other-run"
    (tmp_path / "run-identity.json").write_text(json.dumps(identity), encoding="utf-8")
    with pytest.raises(VerdictError) as raised:
        require_receipts(tmp_path, candidate_sha=SHA, run_id=RUN_ID)
    assert "Run identity receipt" in str(raised.value)
    assert "other-run" in str(raised.value)


def test_structured_pytest_results_from_another_candidate_or_run_are_refused(tmp_path):
    other_run = tmp_path / "other-run.json"
    _write_pytest_results(other_run, {"tests/a.py::test_1": "passed"}, run_id="run-other")
    with pytest.raises(VerdictError) as raised:
        verify_pytest_result_identity([other_run], candidate_sha=SHA, run_id=RUN_ID)
    assert "belong to run" in str(raised.value)

    other_candidate = tmp_path / "other-candidate.json"
    _write_pytest_results(
        other_candidate, {"tests/a.py::test_1": "passed"}, sha="b" * 40
    )
    with pytest.raises(VerdictError) as raised:
        verify_pytest_result_identity([other_candidate], candidate_sha=SHA, run_id=RUN_ID)
    assert "belong to candidate" in str(raised.value)
