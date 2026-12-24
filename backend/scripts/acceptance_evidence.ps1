#requires -Version 5.1
<#
.SYNOPSIS
    Exclusive, UUID-bound evidence reservation helpers.

.DESCRIPTION
    Imported by run_pc_acceptance.ps1. A unique UUID-bound evidence directory is
    reserved exclusively before any log, env file, stage receipt or summary is
    written. The run-identity.json marker is created with FileMode.CreateNew and
    every evidence write checks the marker belongs to the current run.
#>

function Write-ExclusiveUtf8File {
    param([string]$Path, [string]$Content)
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $bytes = $utf8.GetBytes($Content)
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    }
    finally {
        $stream.Dispose()
    }
}

function New-ReservedEvidenceDirectory {
    <#
      Atomically reserve a unique UUID-bound evidence directory and its exclusive
      run-identity.json marker. No log or receipt is written before this returns.
    #>
    param([string]$EvidenceRoot)
    if (-not $EvidenceRoot) { throw "Evidence root is required" }
    if (-not (Test-Path -LiteralPath $EvidenceRoot)) {
        [void][System.IO.Directory]::CreateDirectory($EvidenceRoot)
    }
    $runId = [guid]::NewGuid().ToString("d")
    $startedAt = (Get-Date).ToUniversalTime()
    $stamp = $startedAt.ToString("yyyyMMddTHHmmssZ")
    $evidenceDir = Join-Path $EvidenceRoot ("run-" + $stamp + "-" + $runId)
    # New-Item without -Force throws if the path already exists. Combined with a
    # fresh UUID this makes overwriting another run's evidence impossible.
    New-Item -ItemType Directory -Path $evidenceDir -ErrorAction Stop | Out-Null
    $markerPath = Join-Path $evidenceDir "run-identity.json"
    $marker = [ordered]@{
        schema_version = 1
        run_id = $runId
        evidence_directory = $evidenceDir
        reserved_at_utc = $startedAt.ToString("o")
        candidate_sha = $null
    }
    try {
        Write-ExclusiveUtf8File $markerPath ($marker | ConvertTo-Json -Depth 6)
    }
    catch {
        # Only remove the directory this call just created if marker creation
        # failed. Never touch an existing directory.
        Remove-Item -LiteralPath $evidenceDir -Force -ErrorAction SilentlyContinue
        throw
    }
    return [pscustomobject]@{
        RunId = $runId
        EvidenceDirectory = $evidenceDir
        StartedAtUtc = $startedAt
        MarkerPath = $markerPath
    }
}

function Assert-EvidenceReservation {
    param([string]$EvidenceDir, [string]$RunId)
    if (-not $EvidenceDir -or -not $RunId) {
        throw "Evidence reservation identity is not set; refusing to write evidence"
    }
    $markerPath = Join-Path $EvidenceDir "run-identity.json"
    if (-not (Test-Path -LiteralPath $markerPath)) {
        throw "Evidence directory $EvidenceDir has no run-identity.json reservation; refusing to write"
    }
    try {
        $marker = Get-Content -LiteralPath $markerPath -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    catch {
        throw "Evidence reservation marker is unreadable: $markerPath"
    }
    if ($null -eq $marker -or $marker.schema_version -ne 1 -or $marker.run_id -ne $RunId) {
        throw "Evidence reservation belongs to a different run; refusing to overwrite another run's evidence"
    }
    return $marker
}

function Update-EvidenceCandidate {
    param([string]$EvidenceDir, [string]$RunId, [string]$CandidateSha)
    if ($CandidateSha -notmatch "^[0-9a-f]{40}$") {
        throw "Cannot bind an invalid candidate SHA to evidence"
    }
    $marker = Assert-EvidenceReservation $EvidenceDir $RunId
    $updated = [ordered]@{
        schema_version = 1
        run_id = $marker.run_id
        evidence_directory = $marker.evidence_directory
        reserved_at_utc = $marker.reserved_at_utc
        candidate_sha = $CandidateSha
        candidate_bound_at_utc = (Get-Date).ToUniversalTime().ToString("o")
    }
    $markerPath = Join-Path $EvidenceDir "run-identity.json"
    $tempPath = Join-Path $EvidenceDir (".run-identity." + [guid]::NewGuid().ToString("n") + ".tmp")
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $stream = [System.IO.File]::Open($tempPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $bytes = $utf8.GetBytes(($updated | ConvertTo-Json -Depth 6))
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    }
    finally {
        $stream.Dispose()
    }
    $backupPath = Join-Path $EvidenceDir ("run-identity." + [guid]::NewGuid().ToString("n") + ".bak")
    try {
        [System.IO.File]::Replace($tempPath, $markerPath, $backupPath)
        Remove-Item -LiteralPath $backupPath -Force -ErrorAction SilentlyContinue
    }
    catch {
        Remove-Item -LiteralPath $tempPath -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $backupPath -Force -ErrorAction SilentlyContinue
        throw
    }
}

function Get-FileSha256Hex {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Cannot bind missing evidence file: $Path"
    }
    $hash = Get-FileHash -LiteralPath $Path -Algorithm SHA256
    return $hash.Hash.ToLowerInvariant()
}


function Get-PytestSummaryAccounting {
    <#
      Parse a pytest run's own closing summary line. The whole captured output
      is never authority: a parametrized test id can contain the literal text
      "3 passed, 1 failed in 2.00s" and would otherwise be read as this
      cohort's accounting.

      Fail closed, i.e. return Incomplete = $true, when:
        * no summary line exists (interrupted or truncated output),
        * several distinct summary lines exist (ambiguous outcome),
        * the summary reports deselection, which means the cohort was not the
          whole collected inventory.
    #>
    param([string[]]$Lines = @())
    $result = [ordered]@{
        Complete = $false
        Passed = 0
        Skipped = 0
        Failed = 0
        Errors = 0
        Summary = ""
        Reason = ""
    }
    $summaryCandidates = @()
    foreach ($line in @($Lines)) {
        $text = if ($null -eq $line) { "" } else { [string]$line }
        if ($text -match '^\s*=+.*\b(passed|failed|errors?|skipped|deselected)\b.*=+\s*$') {
            $summaryCandidates += $text.Trim()
        }
    }
    if ($summaryCandidates.Count -eq 0) {
        $result.Reason = "no pytest summary line was emitted (interrupted or truncated output)"
        return [pscustomobject]$result
    }
    $distinct = @($summaryCandidates | Sort-Object -Unique)
    if ($distinct.Count -ne 1) {
        $result.Reason = "$($distinct.Count) conflicting pytest summary lines were emitted"
        return [pscustomobject]$result
    }
    $summary = [string]$distinct[0]
    $result.Summary = $summary
    if ($summary -match '\bdeselected\b') {
        $result.Reason = "the summary reports deselected tests, so the cohort was not the collected inventory"
        return [pscustomobject]$result
    }
    if ($summary -match '(\d+) passed') { $result.Passed = [int]$Matches[1] }
    if ($summary -match '(\d+) skipped') { $result.Skipped = [int]$Matches[1] }
    if ($summary -match '(\d+) failed') { $result.Failed = [int]$Matches[1] }
    if ($summary -match '(\d+) error') { $result.Errors = [int]$Matches[1] }
    $result.Complete = $true
    return [pscustomobject]$result
}
