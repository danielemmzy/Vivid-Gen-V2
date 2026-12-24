#requires -Version 5.1
<#
  Focused regression checks for exclusive UUID-bound evidence reservation.
  Proves same-second and concurrent invocations get distinct directories/markers
  and that another run's evidence cannot be overwritten.
#>
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $scriptDir "acceptance_evidence.ps1")

$root = Join-Path ([System.IO.Path]::GetTempPath()) ("vividgen-evidence-test-" + [guid]::NewGuid().ToString("n"))
New-Item -ItemType Directory -Path $root -ErrorAction Stop | Out-Null
try {
    # Same-second sequential reservations must not collide.
    $runs = @()
    for ($i = 0; $i -lt 6; $i++) {
        $runs += New-ReservedEvidenceDirectory $root
    }
    $dirs = @($runs | ForEach-Object { $_.EvidenceDirectory } | Sort-Object -Unique)
    if ($dirs.Count -ne $runs.Count) {
        throw "Same-second reservations collided: $($dirs.Count) unique for $($runs.Count) runs"
    }
    foreach ($run in $runs) {
        $leaf = Split-Path -Leaf $run.EvidenceDirectory
        if ($leaf -notlike "*-$($run.RunId)") {
            throw "Evidence directory name is not UUID-bound: $leaf vs $($run.RunId)"
        }
        $marker = Assert-EvidenceReservation $run.EvidenceDirectory $run.RunId
        if ($marker.run_id -ne $run.RunId) {
            throw "Evidence marker run_id mismatch for $leaf"
        }
    }

    # Concurrent invocations in separate PowerShell processes must also be unique.
    $helper = Join-Path $scriptDir "acceptance_evidence.ps1"
    $jobs = @()
    for ($i = 0; $i -lt 4; $i++) {
        $jobs += Start-Job -ScriptBlock {
            param($helperPath, $evidenceRoot)
            . $helperPath
            $reservation = New-ReservedEvidenceDirectory $evidenceRoot
            return $reservation | ConvertTo-Json -Compress
        } -ArgumentList $helper, $root
    }
    Wait-Job $jobs | Out-Null
    $jobResults = @($jobs | Receive-Job)
    $jobErrors = @($jobs | ForEach-Object { $_.ChildJobs[0].JobStateInfo.Reason } | Where-Object { $_ })
    Remove-Job $jobs -Force
    if ($jobErrors.Count -gt 0) {
        throw "Concurrent reservation job failed: $($jobErrors -join '; ')"
    }
    if ($jobResults.Count -ne 4) {
        throw "Expected 4 concurrent reservations, got $($jobResults.Count)"
    }
    $concurrentDirs = @($jobResults | ForEach-Object { ($_ | ConvertFrom-Json).EvidenceDirectory } | Sort-Object -Unique)
    if ($concurrentDirs.Count -ne 4) {
        throw "Concurrent reservations collided: $($concurrentDirs.Count) unique"
    }
    foreach ($concurrentDir in $concurrentDirs) {
        if (-not (Test-Path -LiteralPath (Join-Path $concurrentDir "run-identity.json"))) {
            throw "Concurrent reservation missing marker: $concurrentDir"
        }
    }

    # Another run cannot write to or overwrite this run's evidence directory.
    $first = $runs[0]
    $second = $runs[1]
    $sentinel = Join-Path $first.EvidenceDirectory "runner.log"
    [System.IO.File]::WriteAllText($sentinel, "first-run-evidence", (New-Object System.Text.UTF8Encoding($false)))
    $refused = $false
    try {
        [void](Assert-EvidenceReservation $first.EvidenceDirectory $second.RunId)
    }
    catch {
        $refused = $true
    }
    if (-not $refused) {
        throw "A different run id was allowed to use the reserved evidence directory"
    }
    if ((Get-Content -LiteralPath $sentinel -Raw) -ne "first-run-evidence") {
        throw "Another run overwrote the first run's evidence"
    }

    # Candidate binding cannot be changed for another run and rejects invalid SHAs.
    $sha = (1..40 | ForEach-Object { "a" }) -join ""
    Update-EvidenceCandidate $first.EvidenceDirectory $first.RunId $sha
    $bound = Assert-EvidenceReservation $first.EvidenceDirectory $first.RunId
    if ($bound.candidate_sha -ne $sha) {
        throw "Candidate SHA was not bound in the run identity marker"
    }
    $badShaRefused = $false
    try {
        Update-EvidenceCandidate $first.EvidenceDirectory $first.RunId "not-a-sha"
    }
    catch {
        $badShaRefused = $true
    }
    if (-not $badShaRefused) {
        throw "An invalid candidate SHA was accepted into evidence identity"
    }

    # Pytest accounting comes only from the closing summary line.
    $misleading = @(
        'tests/test_acceptance_verdict.py::test_incomplete_pytest_cohorts_are_refused[3 passed, 1 failed in 2.00s] PASSED [  1%]',
        'tests/test_acceptance_verdict.py::test_incomplete_pytest_cohorts_are_refused[5 skipped in 1.00s] PASSED [  2%]',
        '======================= 779 passed in 52.34s ======================='
    )
    $real = Get-PytestSummaryAccounting -Lines $misleading
    if (-not $real.Complete -or $real.Passed -ne 779 -or $real.Skipped -ne 0 -or $real.Failed -ne 0 -or $real.Errors -ne 0) {
        throw "A misleading parametrized id was mistaken for cohort accounting: passed=$($real.Passed) skipped=$($real.Skipped) failed=$($real.Failed) errors=$($real.Errors)"
    }

    # Interrupted / truncated output has no summary line and is incomplete.
    $interrupted = @(
        'tests/test_something.py::test_one PASSED [ 50%]',
        '!!! KeyboardInterrupt !!!'
    )
    $noSummary = Get-PytestSummaryAccounting -Lines $interrupted
    if ($noSummary.Complete) { throw "Output with no summary line was accepted as complete" }

    # Ambiguous: two different summary lines cannot both be authority.
    $ambiguous = @(
        '======================= 3 passed in 1.00s =======================',
        '======================= 779 passed in 52.34s ======================='
    )
    $conflict = Get-PytestSummaryAccounting -Lines $ambiguous
    if ($conflict.Complete) { throw "Conflicting summary lines were accepted as complete evidence" }

    # A summary reporting deselection is not the whole collected inventory.
    $deselected = @('================ 12 passed, 3 deselected in 1.00s ================')
    $partial = Get-PytestSummaryAccounting -Lines $deselected
    if ($partial.Complete) { throw "A summary with deselected tests was accepted as the full cohort" }

    # A failing summary is parsed exactly and is not silently rounded.
    $failing = @('================= 12 failed, 302 passed in 154.34s =================')
    $parsed = Get-PytestSummaryAccounting -Lines $failing
    if (-not $parsed.Complete -or $parsed.Passed -ne 302 -or $parsed.Failed -ne 12) {
        throw "A failing summary was not parsed exactly: passed=$($parsed.Passed) failed=$($parsed.Failed)"
    }

    Write-Output "EVIDENCE_RESERVATION_TESTS_PASS"
}
finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
