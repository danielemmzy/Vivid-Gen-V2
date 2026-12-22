"""Acceptance verdict rules, executable and negatively tested.

Kevin's refusal was not about the launcher's structure but about whether a run
can claim a complete verdict without the mandatory evidence. These rules are the
single source of truth for that decision and are unit-tested in
`tests/test_acceptance_verdict.py`, including the cases that must be refused:

* a report that is missing or unreadable,
* zero executed/passing tests,
* any skipped, flaky or unexpected browser result,
* a mandatory spec/test/project absent from the report,
* an individual mandatory pytest id that was skipped, xfailed, xpassed, failed
  or never executed,
* a missing, malformed or foreign stage receipt,
* a staging receipt that has not been validated and atomically published,
* a partial run (diagnostic flags) presented as complete.

The PowerShell launcher calls `acceptance_verdict` so the shipped rule and the
tested rule cannot drift.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping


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
    """Parse the pytest summary line into counts (secondary text accounting)."""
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


# --- structured pytest results -------------------------------------------------

PYTEST_OUTCOMES = frozenset({"passed", "failed", "skipped", "xfailed", "xpassed", "error"})

#: Structured result receipts that a complete run must contain.
MANDATORY_PYTEST_RESULT_RECEIPTS: tuple[str, ...] = (
    "pytest-results-recovered.json",
    "pytest-results-unit.json",
)


def load_pytest_results(path: str | Path) -> dict[str, str]:
    """Load one machine-readable pytest result file (node id -> outcome)."""
    result_path = Path(path)
    if not result_path.is_file():
        raise VerdictError(f"Missing structured pytest results at {result_path}")
    raw = result_path.read_text(encoding="utf-8")
    if not raw.strip():
        raise VerdictError(f"Structured pytest results at {result_path} are empty")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VerdictError(f"Structured pytest results at {result_path} are not valid JSON") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise VerdictError(f"Structured pytest results at {result_path} have an unknown schema")
    if payload.get("exitstatus") != 0:
        raise VerdictError(
            f"Structured pytest results at {result_path} record a non-zero pytest exit status"
        )
    if payload.get("collection_errors"):
        raise VerdictError(
            f"Structured pytest results at {result_path} record collection errors"
        )
    tests = payload.get("tests")
    if not isinstance(tests, list) or not tests:
        raise VerdictError(f"Structured pytest results at {result_path} contain no tests")
    results: dict[str, str] = {}
    for entry in tests:
        if not isinstance(entry, dict):
            raise VerdictError(f"Structured pytest results at {result_path} contain a malformed entry")
        nodeid = entry.get("nodeid")
        outcome = entry.get("outcome")
        if not isinstance(nodeid, str) or not nodeid.strip():
            raise VerdictError(f"Structured pytest results at {result_path} contain an empty node id")
        if not isinstance(outcome, str) or outcome not in PYTEST_OUTCOMES:
            raise VerdictError(
                f"Structured pytest results at {result_path} contain an unknown outcome for {nodeid}"
            )
        key = nodeid.strip()
        previous = results.get(key)
        if previous is not None and previous != outcome:
            # A test executed twice with different results is not a pass.
            if "passed" in {previous, outcome}:
                results[key] = outcome if outcome != "passed" else previous
            else:
                results[key] = "failed"
        else:
            results[key] = outcome
    return results


def verify_pytest_result_identity(
    paths: Iterable[str | Path], *, candidate_sha: str, run_id: str
) -> None:
    """Refuse structured pytest results from another candidate or run."""
    for path in paths:
        result_path = Path(path)
        try:
            payload = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise VerdictError(f"Structured pytest results at {result_path.name} are unreadable") from exc
        if not isinstance(payload, dict):
            raise VerdictError(f"Structured pytest results at {result_path.name} are not an object")
        if payload.get("candidate_sha") != candidate_sha:
            raise VerdictError(
                f"Structured pytest results at {result_path.name} belong to candidate "
                f"{payload.get('candidate_sha')!r}, not {candidate_sha!r}"
            )
        if payload.get("run_id") != run_id:
            raise VerdictError(
                f"Structured pytest results at {result_path.name} belong to run "
                f"{payload.get('run_id')!r}, not {run_id!r}"
            )


def merge_pytest_results(paths: Iterable[str | Path]) -> dict[str, str]:
    """Merge several structured result files; any non-pass outcome survives."""
    merged: dict[str, str] = {}
    for path in paths:
        current = load_pytest_results(path)
        for nodeid, outcome in current.items():
            if nodeid not in merged:
                merged[nodeid] = outcome
            elif merged[nodeid] != "passed":
                continue
            elif outcome != "passed":
                merged[nodeid] = outcome
    if not merged:
        raise VerdictError("No structured pytest results were supplied")
    return merged


def reconcile_pytest_results(
    expected_ids: Iterable[str], results: Mapping[str, str]
) -> int:
    """Every mandatory collected id must have exactly one passed result.

    Skipped, xfailed, xpassed, failed, errored and missing tests are refused:
    mandatory acceptance requires an actual pass for every collected id. Extra
    executed ids outside the collected mandatory inventory are also refused.
    """
    expected = {line.strip() for line in expected_ids if line and line.strip()}
    if not expected:
        raise VerdictError("Expected pytest inventory is empty; the inventory is unproven")
    observed = {str(key).strip(): str(value) for key, value in results.items()}
    missing = sorted(expected - set(observed))
    if missing:
        preview = ", ".join(missing[:5])
        raise VerdictError(
            f"{len(missing)} mandatory pytest test(s) have no structured result: {preview}"
        )
    not_passed = sorted(
        (nodeid, observed[nodeid])
        for nodeid in expected
        if observed[nodeid] != "passed"
    )
    if not_passed:
        preview = ", ".join(f"{nodeid}={outcome}" for nodeid, outcome in not_passed[:5])
        raise VerdictError(
            f"{len(not_passed)} mandatory pytest test(s) did not pass: {preview}"
        )
    unexpected = sorted(set(observed) - expected)
    if unexpected:
        preview = ", ".join(unexpected[:5])
        raise VerdictError(
            f"{len(unexpected)} executed pytest test(s) are outside the mandatory inventory: {preview}"
        )
    return len(expected)


# --- mandatory inventory and evidence receipts --------------------------------

#: Trees/specs that must contribute executed tests to a complete verdict.
MANDATORY_PYTEST_ID_PREFIXES: tuple[str, ...] = (
    "tests/",
    "tests/integration/",
    "tests/integration_recovered/",
)

#: The exact mandatory Playwright tests per spec file (project chromium).
MANDATORY_PLAYWRIGHT_TESTS: dict[str, tuple[str, ...]] = {
    "editor.spec.ts": (
        "overview is default and Edit opens the generated video",
        "edits autosave and survive a reload",
        "preview render reports real status and never changes the master",
        "the built-in catalog lists images, filters locally, and keeps sounds out of the overlay picker",
        "a title plate inserts with a paired, editable text layer",
        "a catalog sound becomes an audio track, not an image overlay",
        "image overlays insert, edit, reorder, persist, and remove",
        "editor remains usable at tablet and phone widths with reduced motion",
        "a failed master render keeps the previous video and status",
        "brand kit music is referenced by kit, validated by the server, and removable",
        "paid regeneration remains unavailable until an approved quote contract exists",
        "two editing contexts cannot silently overwrite each other",
    ),
    "library.spec.ts": (
        "the generation library loads older pages and keeps filters honest",
        "the project library loads older pages without hiding the cap",
        "login loads the workspace and sidebar navigation reaches each studio section",
        "core pages render real punctuation instead of escape sequences",
        "a project can be renamed from its page and the change persists",
    ),
}

MANDATORY_PLAYWRIGHT_PROJECTS: tuple[str, ...] = ("chromium",)

#: Stage receipts emitted by the launcher; all must match candidate + run.
MANDATORY_STAGE_RECEIPTS: tuple[str, ...] = (
    "preflight",
    "build",
    "infrastructure",
    "migrations",
    "runtime",
    "backend-tests",
    "browser",
    "cleanup",
)

#: Stage receipts must bind these evidence files by SHA-256 hash.
STAGE_ARTIFACT_BINDINGS: dict[str, tuple[str, ...]] = {
    "backend-tests": (
        "pytest-collected.txt",
        "pytest-results-recovered.json",
        "pytest-results-unit.json",
    ),
    "browser": ("playwright-report.json",),
}

ARTIFACT_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


#: Required non-pytest receipts, relative to the run evidence directory.
MANDATORY_RECEIPTS: tuple[str, ...] = (
    "run-identity.json",
    "runner.log",
    "playwright-report.json",
    "pytest-collected.txt",
) + MANDATORY_PYTEST_RESULT_RECEIPTS


def file_sha256(path: str | Path) -> str:
    """Return the lowercase SHA-256 digest of an evidence file."""
    source = Path(path)
    if not source.is_file():
        raise VerdictError(f"Evidence file is missing: {source.name}")
    digest = hashlib.sha256()
    try:
        with source.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise VerdictError(f"Evidence file is unreadable: {source.name}") from exc
    return digest.hexdigest()


def reconcile_pytest_ids(
    expected_ids: Iterable[str], executed_ids: Iterable[str]
) -> int:
    """Legacy text-inventory reconciliation (kept for the old receipt format)."""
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


def _walk_playwright_suites(suites, inherited_file=None):
    """Yield (spec_file, spec_title, test_record) from a Playwright JSON report."""
    if not isinstance(suites, list):
        return
    for suite in suites:
        if not isinstance(suite, dict):
            continue
        suite_file = suite.get("file") or inherited_file
        suite_title = suite.get("title")
        if not suite_file and isinstance(suite_title, str) and suite_title.endswith(".spec.ts"):
            suite_file = suite_title
        for spec in suite.get("specs", []) or []:
            if not isinstance(spec, dict):
                continue
            spec_file = spec.get("file") or suite_file
            spec_title = spec.get("title")
            if not isinstance(spec_file, str) or not isinstance(spec_title, str):
                continue
            for test in spec.get("tests", []) or []:
                if not isinstance(test, dict):
                    continue
                yield spec_file, spec_title, test
        yield from _walk_playwright_suites(suite.get("suites", []), suite_file)


def extract_playwright_tests(report: dict) -> list[dict]:
    """Return structured browser results: spec, title, project, status, outcomes."""
    if not isinstance(report, dict):
        raise VerdictError("Playwright report is not an object")
    records: list[dict] = []
    for spec_file, spec_title, test in _walk_playwright_suites(report.get("suites", [])):
        project = test.get("projectName")
        status = test.get("status")
        if not isinstance(project, str) or not project:
            raise VerdictError(f"Playwright test has no project id: {spec_file}::{spec_title}")
        if not isinstance(status, str) or not status:
            raise VerdictError(f"Playwright test has no status: {spec_file}::{spec_title}")
        outcomes = tuple(
            str(result.get("status"))
            for result in (test.get("results") or [])
            if isinstance(result, dict)
        )
        records.append(
            {
                "id": f"{spec_file}::{spec_title}",
                "spec": spec_file,
                "title": spec_title,
                "project": project,
                "status": status,
                "outcomes": outcomes,
            }
        )
    return records


def verify_playwright_inventory(
    report: dict,
    *,
    required_specs: Iterable[str],
    required_projects: Iterable[str] = MANDATORY_PLAYWRIGHT_PROJECTS,
    required_tests: Mapping[str, Iterable[str]] | None = None,
) -> int:
    """Refuse a browser run that skipped or omitted a mandatory spec/test/project."""
    required_spec_list = list(required_specs)
    required_project_list = list(required_projects)
    if not isinstance(report, dict):
        raise VerdictError("Playwright report is not an object")

    config = report.get("config") if isinstance(report.get("config"), dict) else {}
    declared_projects = {
        project.get("name")
        for project in (config.get("projects") or [])
        if isinstance(project, dict) and isinstance(project.get("name"), str)
    }
    missing_projects = [name for name in required_project_list if name not in declared_projects]
    if missing_projects:
        raise VerdictError(
            "Mandatory browser project(s) not executed: "
            + ", ".join(sorted(missing_projects))
        )

    records = extract_playwright_tests(report)
    if not records:
        raise VerdictError("Playwright report contains no structured test results")
    records_by_id: dict[str, list[dict]] = {}
    for record in records:
        records_by_id.setdefault(record["id"], []).append(record)

    serialized_files = {record["spec"] for record in records}
    missing_specs = [spec for spec in required_spec_list if spec not in serialized_files]
    if missing_specs:
        raise VerdictError(
            "Mandatory browser spec(s) not executed: " + ", ".join(sorted(missing_specs))
        )

    if required_tests is None:
        required_tests = {
            spec: MANDATORY_PLAYWRIGHT_TESTS.get(spec, ()) for spec in required_spec_list
        }
    tested = 0
    missing_tests: list[str] = []
    not_passed: list[str] = []
    for spec, titles in required_tests.items():
        for title in titles:
            test_id = f"{spec}::{title}"
            matches = [
                record
                for record in records_by_id.get(test_id, [])
                if record["project"] in required_project_list
            ]
            if not matches:
                missing_tests.append(test_id)
                continue
            for record in matches:
                outcomes = record["outcomes"]
                if (
                    record["status"] != "expected"
                    or not outcomes
                    or any(outcome != "passed" for outcome in outcomes)
                ):
                    not_passed.append(
                        f"{test_id}[{record['project']}]={record['status']}"
                    )
                    break
            else:
                tested += 1
    if missing_tests:
        preview = ", ".join(missing_tests[:5])
        raise VerdictError(
            f"{len(missing_tests)} mandatory browser test(s) not executed: {preview}"
        )
    if not_passed:
        preview = ", ".join(not_passed[:5])
        raise VerdictError(
            f"{len(not_passed)} mandatory browser test(s) did not pass: {preview}"
        )
    return tested


def require_stage_receipts(
    directory: str | Path,
    *,
    candidate_sha: str,
    run_id: str,
    stages: Iterable[str] = MANDATORY_STAGE_RECEIPTS,
) -> list[str]:
    """Every mandatory stage receipt must belong to this candidate and run."""
    base = Path(directory)
    if not base.is_dir():
        raise VerdictError(f"Evidence directory is missing: {base}")
    required = list(stages)
    missing = [f"stage-{stage}.json" for stage in required if not (base / f"stage-{stage}.json").is_file()]
    if missing:
        raise VerdictError("Missing mandatory stage receipt(s): " + ", ".join(sorted(missing)))
    for stage in required:
        path = base / f"stage-{stage}.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise VerdictError(f"Stage receipt {path.name} is unreadable or malformed") from exc
        if not isinstance(payload, dict):
            raise VerdictError(f"Stage receipt {path.name} is not a JSON object")
        if payload.get("receipt_type") != "stage" or payload.get("stage") != stage:
            raise VerdictError(f"Stage receipt {path.name} has a mismatched stage identity")
        if payload.get("candidate_sha") != candidate_sha:
            raise VerdictError(
                f"Stage receipt {path.name} belongs to candidate {payload.get('candidate_sha')!r}, not {candidate_sha!r}"
            )
        if payload.get("run_id") != run_id:
            raise VerdictError(
                f"Stage receipt {path.name} belongs to run {payload.get('run_id')!r}, not {run_id!r}"
            )
        if payload.get("status") != "passed":
            raise VerdictError(
                f"Stage receipt {path.name} status is {payload.get('status')!r}, not 'passed'"
            )
        artifacts = payload.get("artifacts")
        if not isinstance(artifacts, dict):
            raise VerdictError(f"Stage receipt {path.name} has no artifact hash binding")
        for artifact_name, expected_digest in artifacts.items():
            if (
                not isinstance(artifact_name, str)
                or not artifact_name
                or artifact_name in {".", ".."}
                or Path(artifact_name).name != artifact_name
            ):
                raise VerdictError(f"Stage receipt {path.name} contains an invalid artifact name")
            if not isinstance(expected_digest, str) or not ARTIFACT_SHA256_RE.fullmatch(expected_digest):
                raise VerdictError(
                    f"Stage receipt {path.name} has an invalid hash for {artifact_name}"
                )
            artifact_path = base / artifact_name
            if not artifact_path.is_file():
                raise VerdictError(
                    f"Stage receipt {path.name} binds missing artifact {artifact_name}"
                )
            if file_sha256(artifact_path) != expected_digest:
                raise VerdictError(
                    f"Stage receipt {path.name} artifact hash mismatch for {artifact_name}; report is stale or substituted"
                )
        for artifact_name in STAGE_ARTIFACT_BINDINGS.get(stage, ()):
            if artifact_name not in artifacts:
                raise VerdictError(
                    f"Stage receipt {path.name} does not bind required artifact {artifact_name}"
                )
    return sorted(f"stage-{stage}.json" for stage in required)


def require_receipts(
    directory: str | Path,
    *,
    candidate_sha: str,
    run_id: str,
    required: Iterable[str] = MANDATORY_RECEIPTS,
    summary_name: str = "summary.json",
) -> list[str]:
    """Every mandatory receipt must exist and belong to this run and candidate."""
    base = Path(directory)
    if not base.is_dir():
        raise VerdictError(f"Evidence directory is missing: {base}")
    missing = [name for name in required if not (base / name).is_file()]
    if missing:
        raise VerdictError("Missing mandatory evidence receipt(s): " + ", ".join(sorted(missing)))
    identity_path = base / "run-identity.json"
    try:
        identity = json.loads(identity_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VerdictError("Run identity receipt run-identity.json is unreadable or malformed") from exc
    if not isinstance(identity, dict) or identity.get("schema_version") != 1:
        raise VerdictError("Run identity receipt run-identity.json has an unknown schema")
    if identity.get("run_id") != run_id:
        raise VerdictError(
            f"Run identity receipt belongs to run {identity.get('run_id')!r}, not {run_id!r}"
        )
    if identity.get("candidate_sha") != candidate_sha:
        raise VerdictError(
            f"Run identity receipt belongs to candidate {identity.get('candidate_sha')!r}, not {candidate_sha!r}"
        )
    summary = base / summary_name
    if not summary.is_file():
        raise VerdictError(f"Missing receipt summary at {summary_name}")
    raw = summary.read_text(encoding="utf-8")
    if not raw.strip():
        raise VerdictError(f"{summary_name} is empty")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VerdictError(f"{summary_name} is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise VerdictError(f"{summary_name} is not a JSON object")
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
    if payload.get("status") != "passed":
        raise VerdictError(
            f"Evidence status is {payload.get('status')!r}, not 'passed'"
        )
    verdict = payload.get("verdict")
    if verdict != "complete":
        raise VerdictError(f"Evidence verdict is {verdict!r}, not 'complete'")
    if payload.get("mandatory_complete") is not True:
        raise VerdictError("Evidence does not declare mandatory_complete=true")
    stage_receipts = require_stage_receipts(
        base, candidate_sha=candidate_sha, run_id=run_id
    )
    return sorted(set(required) | set(stage_receipts))


# --- receipt publication --------------------------------------------------------

def write_json_atomic(path: str | Path, payload: object) -> Path:
    """Write JSON to a temporary sibling, flush it, then atomically replace target."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    serialized = json.dumps(payload, indent=2, sort_keys=False)
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def write_staging_receipt(directory: str | Path, payload: object, *, staging_name: str = "summary.staging.json") -> Path:
    """Persist the staging receipt. It is never the published acceptance result."""
    base = Path(directory)
    if not base.is_dir():
        raise VerdictError(f"Evidence directory is missing: {base}")
    return write_json_atomic(base / staging_name, payload)


def publish_complete_receipt(
    directory: str | Path, *, staging_name: str = "summary.staging.json", summary_name: str = "summary.json"
) -> Path:
    """Atomically publish the final summary from a validated staging receipt.

    Interruption before this call leaves only `summary.staging.json`; no final
    `summary.json` exists. A failed `os.replace` leaves the previous state
    unchanged and never creates a final complete receipt.
    """
    base = Path(directory)
    staging = base / staging_name
    final = base / summary_name
    if not staging.is_file():
        raise VerdictError(f"Missing staging receipt at {staging_name}; refusing to publish")
    raw = staging.read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VerdictError(f"Staging receipt {staging_name} is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise VerdictError(f"Staging receipt {staging_name} is not a JSON object")
    if payload.get("status") != "passed" or payload.get("verdict") != "complete":
        raise VerdictError("Refusing to publish a staging receipt that does not claim a complete pass")
    os.replace(staging, final)
    return final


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
        "--required-project",
        action="append",
        default=[],
        help="Project id that must appear in the report (repeatable; default chromium)",
    )
    parser.add_argument(
        "--pytest-inventory",
        default="",
        help="File of collected pytest node ids (one per line)",
    )
    parser.add_argument(
        "--pytest-results",
        action="append",
        default=[],
        help="Structured pytest results JSON (repeatable)",
    )
    parser.add_argument(
        "--pytest-executed",
        default="",
        help="Legacy file of executed pytest node ids (one per line)",
    )
    parser.add_argument("--receipts-dir", default="", help="Run evidence directory")
    parser.add_argument("--candidate", default="", help="Expected candidate SHA")
    parser.add_argument("--run-id", default="", help="Expected acceptance run id")
    parser.add_argument(
        "--publish-complete",
        action="store_true",
        help="Validate every mandatory receipt, then atomically publish summary.staging.json as summary.json",
    )
    args = parser.parse_args(argv)

    try:
        report = load_playwright_report(args.playwright)
        verdict = playwright_verdict(report, required_specs=args.required_spec)
        if args.required_spec:
            verify_playwright_inventory(
                report,
                required_specs=args.required_spec,
                required_projects=args.required_project or MANDATORY_PLAYWRIGHT_PROJECTS,
            )
        if args.pytest_inventory:
            collected = [
                line.strip()
                for line in Path(args.pytest_inventory).read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            verify_pytest_inventory(collected)
            if args.pytest_results:
                results = merge_pytest_results(args.pytest_results)
                reconcile_pytest_results(collected, results)
            elif args.pytest_executed:
                executed = [
                    line.strip()
                    for line in Path(args.pytest_executed).read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                reconcile_pytest_ids(collected, executed)
            else:
                raise VerdictError(
                    "Mandatory pytest inventory requires structured results (--pytest-results)"
                )
        if args.receipts_dir:
            if not args.candidate or not args.run_id:
                raise VerdictError(
                    "Receipt verification requires --candidate and --run-id"
                )
            if args.pytest_results:
                verify_pytest_result_identity(
                    args.pytest_results,
                    candidate_sha=args.candidate,
                    run_id=args.run_id,
                )
            summary_name = "summary.staging.json" if args.publish_complete else "summary.json"
            require_receipts(
                args.receipts_dir,
                candidate_sha=args.candidate,
                run_id=args.run_id,
                summary_name=summary_name,
            )
            if args.publish_complete:
                final = publish_complete_receipt(args.receipts_dir)
                print(f"ACCEPTANCE RECEIPT PUBLISHED: {final}")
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
