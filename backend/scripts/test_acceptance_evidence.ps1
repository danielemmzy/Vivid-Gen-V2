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

    Write-Output "EVIDENCE_RESERVATION_TESTS_PASS"
}
finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
