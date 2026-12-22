#requires -Version 5.1
<#
.SYNOPSIS
    Fail-closed Windows PC acceptance runner for the isolated V2 test runtime.

.DESCRIPTION
    Runs the Docker/PostgreSQL/Redis/production-Next.js acceptance stack for a
    clean, published candidate and drives the host Playwright browser suite.
    Every phase writes sanitized evidence to a timestamped directory. The
    runner refuses pre-existing project resources and non-loopback targets.

    Requires on the PC: Docker Desktop/engine, Python 3.10+, Node 18+/npm,
    Git, frontend/node_modules installed, and Playwright Chromium installed.

.PARAMETER EvidenceRoot
    Optional directory under which the timestamped evidence folder is created.
    Defaults to $env:TEMP\vividgen-pc-acceptance.

.PARAMETER KeepRuntime
    Leave the isolated Compose project running for inspection. The generated
    run-specific env file in the evidence directory is retained so
    `docker compose ... down` can still interpolate its values. A KeepRuntime
    run is recorded as PARTIAL, never as a complete acceptance verdict.
    Default behavior removes only positively identified run-owned resources.

.PARAMETER SkipBrowser
    Run migrations, live identity checks, readbacks and backend recovered
    tests, but skip seeding and the host Playwright browser journey.
#>
[CmdletBinding()]
param(
    [string]$EvidenceRoot = "",
    [switch]$KeepRuntime,
    [switch]$SkipBrowser
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$script:PhaseResults = @()
$script:TestTotals = @()
$script:BrowserVerdict = $null
$script:CleanupNotes = @()
$script:LogFile = $null
$script:LastOutput = @()
$script:ProcessEnvBackup = @{}
$script:FinalStatus = "failed"
$script:FinalError = $null
# Run identity is created before any Docker call so every resource, receipt and
# stage belongs to exactly one run even if preflight fails.
$script:RunId = $null
$script:RunStartedAt = $null
$script:ProjectName = $null
$script:PgVolume = $null
$script:RedisVolume = $null
$script:NetworkName = $null
$script:OwnedContainerIds = @()

function Write-Log {
    param([string]$Message)
    $line = "{0} {1}" -f (Get-Date).ToUniversalTime().ToString("o"), $Message
    Write-Host $line
    if ($script:LogFile) {
        Add-Content -LiteralPath $script:LogFile -Value $line -Encoding UTF8
    }
}

function Set-HostEnv {
    param([string]$Name, [string]$Value)
    if (-not $script:ProcessEnvBackup.ContainsKey($Name)) {
        $script:ProcessEnvBackup[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process")
    }
    [Environment]::SetEnvironmentVariable($Name, $Value, "Process")
}

function Restore-HostEnv {
    foreach ($name in @($script:ProcessEnvBackup.Keys)) {
        [Environment]::SetEnvironmentVariable($name, $script:ProcessEnvBackup[$name], "Process")
    }
    $script:ProcessEnvBackup.Clear()
}

function Resolve-Executable {
    param([string]$Name)
    $command = Get-Command $Name -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $command) {
        throw "Required command not found: $Name"
    }
    if ($command.Path) { return $command.Path }
    if ($command.Source) { return $command.Source }
    return $Name
}

function Invoke-Checked {
    param(
        [string]$Label,
        [string]$FilePath,
        [string[]]$Arguments = @(),
        [hashtable]$EnvOverrides = @{}
    )
    Write-Log ("RUN [{0}]: {1} {2}" -f $Label, $FilePath, ($Arguments -join " "))
    $savedOverrides = @{}
    foreach ($key in @($EnvOverrides.Keys)) {
        $savedOverrides[$key] = [Environment]::GetEnvironmentVariable($key, "Process")
        [Environment]::SetEnvironmentVariable($key, [string]$EnvOverrides[$key], "Process")
    }
    $lines = New-Object System.Collections.Generic.List[string]
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $code = 0
    try {
        & $FilePath @Arguments 2>&1 | ForEach-Object {
            $text = if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { [string]$_ }
            $lines.Add($text)
            Write-Log ("  " + $text)
        }
        $nativeCode = $LASTEXITCODE
        if ($null -ne $nativeCode) { $code = [int]$nativeCode }
    }
    finally {
        $ErrorActionPreference = $previousPreference
        foreach ($key in @($savedOverrides.Keys)) {
            [Environment]::SetEnvironmentVariable($key, $savedOverrides[$key], "Process")
        }
    }
    $script:LastOutput = $lines.ToArray()
    $script:PhaseResults += [pscustomobject]@{ label = $Label; exit_code = $code }
    if ($code -ne 0) {
        throw "Command failed [$Label] with exit code $code"
    }
}

function Invoke-ContainerPsql {
    param(
        [string]$Label,
        [string]$ContainerId,
        [string]$Sql
    )
    Write-Log ("RUN [{0}]: docker exec psql readback" -f $Label)
    $lines = New-Object System.Collections.Generic.List[string]
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $code = 0
    try {
        $Sql | & $script:DockerExe exec -i $ContainerId psql -X -v ON_ERROR_STOP=1 -U vividgen_test -d vividgen_p0_test -At -F "|" 2>&1 | ForEach-Object {
            $text = if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { [string]$_ }
            $lines.Add($text)
            Write-Log ("  " + $text)
        }
        $nativeCode = $LASTEXITCODE
        if ($null -ne $nativeCode) { $code = [int]$nativeCode }
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    $script:LastOutput = @($lines.ToArray() | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $script:PhaseResults += [pscustomobject]@{ label = $Label; exit_code = $code }
    if ($code -ne 0) {
        throw "Database readback failed [$Label] with exit code $code"
    }
}

function Invoke-ContainerAppIdentity {
    <# Live PostgreSQL identity check as the non-superuser application role. #>
    param([string]$ContainerId, [string]$InstanceId, [string]$Password)
    $sql = "SELECT current_database() || '|' || current_user || '|' || coalesce(current_setting('cluster_name', true), '') || '|' || (SELECT rolsuper::text FROM pg_roles WHERE rolname = current_user);"
    $lines = New-Object System.Collections.Generic.List[string]
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $code = 0
    try {
        $sql | & $script:DockerExe exec -i -e "PGPASSWORD=$Password" $ContainerId psql -X -v ON_ERROR_STOP=1 -U vividgen_app -d vividgen_p0_test -At -F "|" 2>&1 | ForEach-Object {
            $text = if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { [string]$_ }
            $lines.Add($text.Trim())
        }
        $nativeCode = $LASTEXITCODE
        if ($null -ne $nativeCode) { $code = [int]$nativeCode }
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) { throw "Live PostgreSQL application identity check failed with exit code $code" }
    $observed = @($lines | Where-Object { $_ })
    $expected = "vividgen_p0_test|vividgen_app|vividgen-test-$InstanceId|false"
    if ($observed.Count -ne 1 -or $observed[0] -ne $expected) {
        throw "Live PostgreSQL application identity mismatch: expected '$expected', got '$($observed -join '; ')'"
    }
    Write-Log "Live PostgreSQL application identity confirmed: $expected"
}

function Invoke-ContainerRedisIdentity {
    <# Live Redis identity check for this run's instance marker. #>
    param([string]$ContainerId, [string]$InstanceId, [string]$Password)
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $code = 0
    try {
        $output = @(& $script:DockerExe exec -e "REDISCLI_AUTH=$Password" $ContainerId redis-cli -n 15 GET vividgen:test-instance-id 2>&1)
        $nativeCode = $LASTEXITCODE
        if ($null -ne $nativeCode) { $code = [int]$nativeCode }
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) { throw "Live Redis identity check failed with exit code $code" }
    $values = @($output | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ })
    if ($values.Count -ne 1 -or $values[0] -ne $InstanceId) {
        throw "Live Redis instance identity mismatch: expected '$InstanceId', got '$($values -join '; ')'"
    }
    Write-Log "Live Redis identity confirmed: $InstanceId"
}

function Get-ProjectContainerId {
    param([string]$Service)
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & $script:DockerExe ps -q `
            --filter "label=com.docker.compose.project=$script:ProjectName" `
            --filter "label=com.docker.compose.service=$Service" 2>$null
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) { throw "Could not query the isolated container for $Service" }
    $ids = @($output | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ })
    if ($ids.Count -ne 1) {
        throw "Expected exactly one running container for $Service, found $($ids.Count)"
    }
    return $ids[0]
}

function Wait-ServiceHealthy {
    param([string]$Service, [int]$TimeoutSeconds = 240)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $containerId = Get-ProjectContainerId $Service
            $previousPreference = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                $status = (& $script:DockerExe inspect `
                    --format "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}" `
                    $containerId 2>$null | Select-Object -First 1)
                $statusCode = $LASTEXITCODE
            }
            finally {
                $ErrorActionPreference = $previousPreference
            }
            if ($statusCode -eq 0 -and $status) {
                $health = ([string]$status).Trim()
                if ($health -eq "healthy") {
                    Write-Log "Service healthy: $Service"
                    return
                }
                if ($health -in @("unhealthy", "exited", "dead")) {
                    throw "Service $Service reported state $health"
                }
            }
        }
        catch {
            if ($_.Exception.Message -like "Service * reported state *") { throw }
        }
        Start-Sleep -Seconds 2
    }
    throw "Timed out waiting for $Service health after $TimeoutSeconds seconds"
}

function Wait-ServiceRunning {
    param([string]$Service, [int]$TimeoutSeconds = 60)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $containerId = Get-ProjectContainerId $Service
            $previousPreference = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            try {
                $running = (& $script:DockerExe inspect --format "{{.State.Running}}" $containerId 2>$null | Select-Object -First 1)
                $code = $LASTEXITCODE
            }
            finally {
                $ErrorActionPreference = $previousPreference
            }
            if ($code -eq 0 -and ([string]$running).Trim() -eq "true") {
                Write-Log "Service running: $Service"
                return
            }
        }
        catch {
            # Container may not be created yet.
        }
        Start-Sleep -Seconds 1
    }
    throw "Timed out waiting for $Service to be running"
}

function Assert-Readback {
    param([string]$Label, [string]$Actual, [string]$Expected)
    if ($Actual -ne $Expected) {
        throw "Readback failed [$Label]: expected '$Expected', got '$Actual'"
    }
}

function Assert-PytestSummary {
    <#
      Test accounting: a zero-pass or skipped/failed run exits 0 in some
      configurations, which would let a partial run look like acceptance.
    #>
    param([string]$Label)
    $text = ($script:LastOutput -join "`n")
    $passed = 0
    $skipped = 0
    $failed = 0
    $errors = 0
    if ($text -match "(\d+) passed") { $passed = [int]$Matches[1] }
    if ($text -match "(\d+) skipped") { $skipped = [int]$Matches[1] }
    if ($text -match "(\d+) failed") { $failed = [int]$Matches[1] }
    if ($text -match "(\d+) error") { $errors = [int]$Matches[1] }
    $record = [pscustomobject]@{
        label    = $Label
        passed   = $passed
        skipped  = $skipped
        failed   = $failed
        errors   = $errors
    }
    $script:TestTotals += $record
    if ($passed -le 0) {
        throw "[$Label] reported no passing tests; this is not acceptance evidence"
    }
    if ($skipped -ne 0 -or $failed -ne 0 -or $errors -ne 0) {
        throw "[$Label] must not skip or fail: passed=$passed skipped=$skipped failed=$failed errors=$errors"
    }
    Write-Log ("TEST ACCOUNTING [{0}]: passed={1} skipped={2} failed={3} errors={4}" -f $Label, $passed, $skipped, $failed, $errors)
    return $record
}

function Read-PlaywrightVerdict {
    <#
      Browser verdict from the machine-readable Playwright report, not from a
      bare exit code: a suite that runs zero tests, skips mandatory specs or
      reports flakiness must never be recorded as a browser pass.
    #>
    param([string]$JsonPath)
    if (-not (Test-Path -LiteralPath $JsonPath)) {
        throw "Missing Playwright JSON report at $JsonPath; the browser verdict must be evidence-backed"
    }
    $raw = Get-Content -LiteralPath $JsonPath -Raw
    if (-not $raw) { throw "Playwright JSON report at $JsonPath is empty" }
    $report = $raw | ConvertFrom-Json
    $stats = $report.stats
    if ($null -eq $stats) { throw "Playwright JSON report has no stats block" }
    $expected = [int]$stats.expected
    $unexpected = [int]$stats.unexpected
    $skipped = [int]$stats.skipped
    $flaky = [int]$stats.flaky
    if ($expected -le 0) {
        throw "Playwright reported no passing tests; a zero-test browser phase is not acceptance"
    }
    if ($unexpected -ne 0) {
        throw "Playwright reported $unexpected unexpected result(s)"
    }
    if ($skipped -ne 0) {
        throw "Playwright skipped $skipped test(s); mandatory browser coverage must not be skipped"
    }
    if ($flaky -ne 0) {
        throw "Playwright reported $flaky flaky test(s); re-run before recording a verdict"
    }
    foreach ($spec in @("editor.spec.ts", "library.spec.ts")) {
        if ($raw -notmatch [regex]::Escape($spec)) {
            throw "Playwright report does not include the mandatory spec $spec"
        }
    }
    # The shipped verdict rule is the same executable rule the unit tests cover
    # (backend/app/testing/acceptance_verdict.py). Running it here means the
    # launcher cannot drift from the tested policy.
    $verdictArgs = @("-m", "app.testing.acceptance_verdict", "--playwright", $JsonPath,
        "--required-spec", "editor.spec.ts", "--required-spec", "library.spec.ts",
        "--required-project", "chromium",
        "--pytest-inventory", (Join-Path $evidenceDir "pytest-collected.txt"),
        "--pytest-results", (Join-Path $evidenceDir "pytest-results-recovered.json"),
        "--pytest-results", (Join-Path $evidenceDir "pytest-results-unit.json"))
    Push-Location (Join-Path $repoRoot "backend")
    try {
        Invoke-Checked "acceptance verdict policy" $pythonExe $verdictArgs
    }
    finally {
        Pop-Location
    }
    $verdict = [pscustomobject]@{
        expected   = $expected
        unexpected = $unexpected
        skipped    = $skipped
        flaky      = $flaky
    }
    $script:BrowserVerdict = $verdict
    Write-Log ("BROWSER VERDICT: passed={0} unexpected={1} skipped={2} flaky={3}" -f $expected, $unexpected, $skipped, $flaky)
    return $verdict
}

function New-EvidenceSummaryObject {
    param([string]$StatusValue)
    $verdictValue = if ($StatusValue -eq "passed") { "complete" }
                    elseif ($StatusValue -eq "partial") { "partial" }
                    else { "incomplete" }
    return [ordered]@{
        generated_at_utc = (Get-Date).ToUniversalTime().ToString("o")
        status = $StatusValue
        run_id = $script:RunId
        error = $script:FinalError
        evidence_directory = $evidenceDir
        candidate = [ordered]@{
            branch = $branch
            head_sha = $headSha
            remote_sha = $remoteSha
            clean_worktree = $true
        }
        tools = $tools
        phases = @($script:PhaseResults)
        cleanup_notes = @($script:CleanupNotes)
        # `verdict` is only ever "complete" when every mandatory cohort ran
        # with asserted accounting, structured results and validated receipts.
        verdict = $verdictValue
        mandatory_complete = ($StatusValue -eq "passed")
        test_accounting = @($script:TestTotals)
        browser_verdict = $script:BrowserVerdict
        browser_phase = (-not $SkipBrowser)
        kept_runtime = [bool]$KeepRuntime
        generated_env_file = $(if ($KeepRuntime -and $envFileCreated) { $envFile } else { $null })
    }
}

function Get-PytestCollectedIds {
    <# Extract collected node ids from `pytest --collect-only -q` output. #>
    param([string[]]$Lines)
    $ids = New-Object System.Collections.Generic.List[string]
    foreach ($line in @($Lines)) {
        $text = ([string]$line).Trim()
        if ($text -match '^tests/[^\s:]+\.py::\S') { $ids.Add($text) }
    }
    return @($ids | Sort-Object -Unique)
}

function Get-ContainerOwnershipState {
    <#
      Positively identify one container: Compose project label, run label,
      run instance id in the container environment, and creation after this
      run started. Any missing or mismatched field means NOT owned.
    #>
    param([string]$ContainerId, [string]$Stage)
    if (-not $script:RunStartedAt) {
        throw "Run start time is not recorded; ownership cannot be proven during [$Stage]"
    }
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $labels = (& $script:DockerExe inspect --format '{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "vividgen.acceptance.run"}}' $ContainerId 2>&1 | Select-Object -First 1)
        $envDump = @(& $script:DockerExe inspect --format "{{range .Config.Env}}{{println .}}{{end}}" $ContainerId 2>&1)
        $created = (& $script:DockerExe inspect --format "{{.Created}}" $ContainerId 2>&1 | Select-Object -First 1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) {
        throw "Could not inspect container $ContainerId during [$Stage]"
    }
    $labelText = ([string]$labels).Trim()
    $labelParts = $labelText -split "\|", 2
    $projectLabel = if ($labelParts.Count -ge 1) { $labelParts[0] } else { "" }
    $runLabel = if ($labelParts.Count -ge 2) { $labelParts[1] } else { "" }
    if ($projectLabel -ne $script:ProjectName) {
        return @{ Owned = $false; Reason = "container $ContainerId has project label '$projectLabel', not '$($script:ProjectName)'" }
    }
    if ($runLabel -ne $instanceId) {
        return @{ Owned = $false; Reason = "container $ContainerId has run label '$runLabel', not '$instanceId'" }
    }
    $hasRunId = @($envDump | Where-Object { ([string]$_).Trim() -eq "VIVIDGEN_TEST_INSTANCE_ID=$instanceId" })
    if ($hasRunId.Count -ne 1) {
        return @{ Owned = $false; Reason = "container $ContainerId does not carry this run's instance id in its environment" }
    }
    $createdAt = [datetime]::MinValue
    if (-not [datetime]::TryParse(([string]$created).Trim(), [ref]$createdAt)) {
        return @{ Owned = $false; Reason = "container $ContainerId has an unreadable creation time" }
    }
    if ($createdAt.ToUniversalTime() -lt $script:RunStartedAt.AddSeconds(-5)) {
        return @{ Owned = $false; Reason = "container $ContainerId predates this run" }
    }
    return @{ Owned = $true; Reason = "" }
}

function Test-RunVolumeOwnershipState {
    param([string]$VolumeName, [string]$Stage)
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $labels = (& $script:DockerExe volume inspect --format '{{index .Labels "com.docker.compose.project"}}|{{index .Labels "vividgen.acceptance.run"}}' $VolumeName 2>&1 | Select-Object -First 1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) {
        return @{ Exists = $false; Owned = $false; Reason = "volume $VolumeName is absent during [$Stage]" }
    }
    $labelParts = (([string]$labels).Trim()) -split "\|", 2
    $projectLabel = if ($labelParts.Count -ge 1) { $labelParts[0] } else { "" }
    $runLabel = if ($labelParts.Count -ge 2) { $labelParts[1] } else { "" }
    $owned = ($projectLabel -eq $script:ProjectName) -and ($runLabel -eq $instanceId)
    return @{
        Exists = $true
        Owned = $owned
        Reason = $(if ($owned) { "" } else { "volume $VolumeName labels project='$projectLabel' run='$runLabel' do not match this run" })
    }
}

function Test-RunNetworkOwnershipState {
    param([string]$Stage)
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $info = (& $script:DockerExe network inspect --format '{{.Internal}}|{{index .Labels "com.docker.compose.project"}}|{{index .Labels "vividgen.acceptance.run"}}' $script:NetworkName 2>&1 | Select-Object -First 1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) {
        return @{ Exists = $false; Owned = $false; Reason = "network $($script:NetworkName) is absent during [$Stage]" }
    }
    $parts = (([string]$info).Trim()) -split "\|", 3
    $internal = if ($parts.Count -ge 1) { $parts[0] } else { "" }
    $projectLabel = if ($parts.Count -ge 2) { $parts[1] } else { "" }
    $runLabel = if ($parts.Count -ge 3) { $parts[2] } else { "" }
    $owned = ($internal -eq "true") -and ($projectLabel -eq $script:ProjectName) -and ($runLabel -eq $instanceId)
    return @{
        Exists = $true
        Owned = $owned
        Reason = $(if ($owned) { "" } else { "network $($script:NetworkName) internal='$internal' labels project='$projectLabel' run='$runLabel' do not match this run" })
    }
}

function Register-OwnedContainers {
    <#
      Record containers positively identified as belonging to THIS run. Called
      after each startup and again before cleanup so an early failure can still
      remove exactly what this run created; foreign containers are never added.
    #>
    param([string]$Stage)
    if (-not $instanceId -or -not $script:RunStartedAt) { return }
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $ids = @(& $script:DockerExe ps -a -q --filter "label=com.docker.compose.project=$($script:ProjectName)" 2>&1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) { throw "Could not enumerate run containers during [$Stage]" }
    $added = 0
    foreach ($raw in @($ids)) {
        $id = ([string]$raw).Trim()
        if (-not $id -or ($script:OwnedContainerIds -contains $id)) { continue }
        $state = Get-ContainerOwnershipState $id $Stage
        if (-not $state.Owned) { continue }
        $script:OwnedContainerIds += $id
        $added++
    }
    if ($added -gt 0) {
        Write-Log "Recorded $added run-owned container(s) [$Stage]; total $($script:OwnedContainerIds.Count)"
    }
}

function Assert-RunResourceOwnership {
    <#
      Prove every container wearing this run's Compose project label belongs
      to THIS run, and that both named volumes and the internal network carry
      this run's labels. A container id or Compose name alone is not ownership.
    #>
    param([string]$Stage)
    if (-not $script:RunStartedAt) { throw "Run start time is not recorded; ownership cannot be proven" }
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $ids = @(& $script:DockerExe ps -a -q --filter "label=com.docker.compose.project=$($script:ProjectName)" 2>&1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) { throw "Could not enumerate run containers during [$Stage]" }
    $containerIds = @($ids | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ })
    if ($containerIds.Count -eq 0) { throw "No containers found during [$Stage]; ownership cannot be proven" }
    foreach ($id in $containerIds) {
        $state = Get-ContainerOwnershipState $id $Stage
        if (-not $state.Owned) {
            throw "Refusing [$Stage]: $($state.Reason)"
        }
    }
    foreach ($volumeName in @($script:PgVolume, $script:RedisVolume)) {
        $volume = Test-RunVolumeOwnershipState $volumeName $Stage
        if (-not $volume.Exists -or -not $volume.Owned) {
            throw "Refusing [$Stage]: $($volume.Reason)"
        }
    }
    $network = Test-RunNetworkOwnershipState $Stage
    if (-not $network.Exists -or -not $network.Owned) {
        throw "Refusing [$Stage]: $($network.Reason)"
    }
    $script:VerifiedContainerIds = $containerIds
    Write-Log "OWNERSHIP [$Stage]: $($containerIds.Count) container(s), 2 volume(s), 1 network proven for run $instanceId"
}

function Assert-CleanupOwnership {
    <#
      Prove every project-labelled container, named volume and the network were
      positively identified as belonging to THIS run before any removal.
    #>
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $current = @(& $script:DockerExe ps -a -q --filter "label=com.docker.compose.project=$($script:ProjectName)" 2>&1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) {
        throw "Could not verify cleanup ownership for project $($script:ProjectName)"
    }
    $currentIds = @($current | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ })
    $foreign = @($currentIds | Where-Object { $script:OwnedContainerIds -notcontains $_ })
    if ($foreign.Count -gt 0) {
        throw "Refusing cleanup: $($foreign.Count) container(s) with project label $($script:ProjectName) were not recorded as owned by this run ($($foreign -join ', '))"
    }
    foreach ($id in $currentIds) {
        $state = Get-ContainerOwnershipState $id "before cleanup"
        if (-not $state.Owned) {
            throw "Refusing cleanup: $($state.Reason)"
        }
    }
    $leftovers = @()
    foreach ($volumeName in @($script:PgVolume, $script:RedisVolume)) {
        $volume = Test-RunVolumeOwnershipState $volumeName "before cleanup"
        if ($volume.Exists) {
            if (-not $volume.Owned) { throw "Refusing cleanup: $($volume.Reason)" }
            $leftovers += "volume:$volumeName"
        }
    }
    $network = Test-RunNetworkOwnershipState "before cleanup"
    if ($network.Exists) {
        if (-not $network.Owned) { throw "Refusing cleanup: $($network.Reason)" }
        $leftovers += "network:$($script:NetworkName)"
    }
    if ($currentIds.Count -eq 0 -and $leftovers.Count -eq 0) {
        Write-Log "CLEANUP: this run created no containers or project resources; nothing to remove"
        return $false
    }
    Write-Log "CLEANUP: all $($currentIds.Count) container(s), $($leftovers.Count) project resource(s) positively identified for run $instanceId"
    return $true
}

function Assert-RunResourcesRemoved {
    param([string]$Stage)
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $ids = @(& $script:DockerExe ps -a -q --filter "label=com.docker.compose.project=$($script:ProjectName)" 2>&1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) { throw "Could not verify cleanup completion during [$Stage]" }
    $remaining = @($ids | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ })
    if ($remaining.Count -gt 0) {
        throw "Cleanup left $($remaining.Count) project container(s) behind: $($remaining -join ', ')"
    }
    foreach ($volumeName in @($script:PgVolume, $script:RedisVolume)) {
        $volume = Test-RunVolumeOwnershipState $volumeName $Stage
        if ($volume.Exists) { throw "Cleanup left volume $volumeName behind" }
    }
    $network = Test-RunNetworkOwnershipState $Stage
    if ($network.Exists) { throw "Cleanup left network $($script:NetworkName) behind" }
}

function New-HexSecret {
    param([int]$ByteCount = 32)
    $bytes = New-Object byte[] $ByteCount
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
    }
    finally {
        $generator.Dispose()
    }
    return ([BitConverter]::ToString($bytes)).Replace("-", "").ToLowerInvariant()
}

function Write-JsonAtomically {
    <#
      Write JSON to a temp file, flush it, then replace/move it atomically.
      A failed write never leaves a partial target file.
    #>
    param([string]$Path, $Payload)
    $json = $Payload | ConvertTo-Json -Depth 12
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $temp = "$Path.tmp-$([guid]::NewGuid().ToString('n'))"
    $stream = [System.IO.File]::Open($temp, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $bytes = $utf8.GetBytes($json)
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    }
    finally {
        $stream.Dispose()
    }
    try {
        if (Test-Path -LiteralPath $Path) {
            [System.IO.File]::Replace($temp, $Path, $null)
        }
        else {
            [System.IO.File]::Move($temp, $Path)
        }
    }
    catch {
        Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue
        throw
    }
    return $Path
}

function Write-CredentialFileExclusive {
    <# Create the run-specific env file exclusively before any Compose call. #>
    param([string]$Path, [string[]]$Lines)
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $bytes = $utf8.GetBytes((($Lines -join "`r`n") + "`r`n"))
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    }
    finally {
        $stream.Dispose()
    }
}

function Write-StageReceipt {
    <# One stage receipt bound to this candidate SHA and run id. #>
    param([string]$Stage)
    if (-not $script:RunId -or -not $headSha) {
        throw "Cannot write stage receipt [$Stage] before candidate and run identity are known"
    }
    $payload = [ordered]@{
        receipt_type = "stage"
        stage = $Stage
        candidate_sha = $headSha
        run_id = $script:RunId
        status = "passed"
        recorded_at_utc = (Get-Date).ToUniversalTime().ToString("o")
    }
    $path = Join-Path $evidenceDir ("stage-" + $Stage + ".json")
    [void](Write-JsonAtomically $path $payload)
    Write-Log "Stage receipt written: $Stage"
}

$script:DockerExe = Resolve-Executable "docker"
$pythonExe = Resolve-Executable "python"
$nodeExe = Resolve-Executable "node"
$gitExe = Resolve-Executable "git"
$npmExe = Resolve-Executable "npm"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDir = Split-Path -Parent $scriptDir
$repoRoot = Split-Path -Parent $backendDir
$frontendDir = Join-Path $repoRoot "frontend"
$composeFile = Join-Path $backendDir "docker-compose.test.yml"
$verifierPath = Join-Path $backendDir "scripts\verify_isolated_test_runtime.py"
$seedScript = Join-Path $frontendDir "e2e\seed-editor.mjs"

if (-not $EvidenceRoot) {
    $EvidenceRoot = Join-Path ([System.IO.Path]::GetTempPath()) "vividgen-pc-acceptance"
}
$stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$evidenceDir = Join-Path $EvidenceRoot ("run-" + $stamp)
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
$script:LogFile = Join-Path $evidenceDir "runner.log"
Write-Log "Windows PC acceptance runner started"
Write-Log "Evidence directory: $evidenceDir"

# Exclusive run identity: run-specific Compose project, env file, volumes and network.
$instanceId = [guid]::NewGuid().ToString("d")
$script:RunId = $instanceId
$script:RunStartedAt = (Get-Date).ToUniversalTime()
$script:ProjectName = "vividgen-accept-$instanceId"
$script:PgVolume = "$($script:ProjectName)_pgdata"
$script:RedisVolume = "$($script:ProjectName)_redisdata"
$script:NetworkName = "$($script:ProjectName)_isolated"
$envFile = Join-Path $evidenceDir "runtime.env"
Write-Log "Run identity: $instanceId (Compose project $($script:ProjectName))"

$envFileCreated = $false
$fixtureSeedAttempted = $false
$fixtureCleanSucceeded = $false
$branch = $null
$headSha = $null
$remoteSha = $null
$tools = [ordered]@{}

try {
    if (Test-Path -LiteralPath $envFile) {
        throw "Run-specific env file already exists: $envFile"
    }
    if (Test-Path -LiteralPath (Join-Path $evidenceDir "summary.json")) {
        throw "Evidence directory already has a final summary; refusing to overwrite"
    }
    Write-Log "PHASE preflight"

    if (-not (Test-Path -LiteralPath $composeFile)) { throw "Missing compose file: $composeFile" }
    if (-not (Test-Path -LiteralPath $verifierPath)) { throw "Missing isolation verifier: $verifierPath" }
    if (-not (Test-Path -LiteralPath $frontendDir)) { throw "Missing frontend directory: $frontendDir" }
    if (-not (Test-Path -LiteralPath (Join-Path $frontendDir "node_modules"))) {
        throw "frontend/node_modules is missing; run npm ci in frontend before acceptance"
    }

    Invoke-Checked "docker version" $script:DockerExe @("version", "--format", "{{.Server.Version}}")
    $tools["docker_server"] = ($script:LastOutput -join " ").Trim()
    Invoke-Checked "docker compose version" $script:DockerExe @("compose", "version")
    $tools["docker_compose"] = ($script:LastOutput -join " ").Trim()
    Invoke-Checked "python version" $pythonExe @("--version")
    $pythonVersionText = ($script:LastOutput -join " ").Trim()
    $tools["python"] = $pythonVersionText
    if ($pythonVersionText -notmatch "Python (\d+)\.(\d+)") {
        throw "Could not determine Python version from: $pythonVersionText"
    }
    if (([int]$Matches[1] -lt 3) -or (([int]$Matches[1] -eq 3) -and ([int]$Matches[2] -lt 10))) {
        throw "Python 3.10+ is required for the host verifier"
    }
    Invoke-Checked "node version" $nodeExe @("--version")
    $tools["node"] = ($script:LastOutput -join " ").Trim()
    Invoke-Checked "npm version" $npmExe @("--version")
    $tools["npm"] = ($script:LastOutput -join " ").Trim()
    Invoke-Checked "git version" $gitExe @("--version")
    $tools["git"] = ($script:LastOutput -join " ").Trim()

    $branch = (& $gitExe -C $repoRoot rev-parse --abbrev-ref HEAD 2>&1 | Select-Object -First 1).ToString().Trim()
    if ($LASTEXITCODE -ne 0 -or -not $branch -or $branch -eq "HEAD") {
        throw "Acceptance must run from a named git branch"
    }
    $dirty = @(& $gitExe -C $repoRoot status --porcelain 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Could not read git status" }
    if (@($dirty | Where-Object { $_.ToString().Trim() }).Count -ne 0) {
        throw "Candidate worktree has uncommitted/untracked changes; commit and publish before PC acceptance"
    }
    $headSha = (& $gitExe -C $repoRoot rev-parse HEAD 2>&1 | Select-Object -First 1).ToString().Trim()
    if ($LASTEXITCODE -ne 0 -or $headSha -notmatch "^[0-9a-f]{40}$") {
        throw "Could not resolve candidate HEAD SHA"
    }
    $remoteOutput = @(& $gitExe -C $repoRoot ls-remote --heads origin $branch 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Could not verify the published branch tip on origin" }
    $remoteLine = @($remoteOutput | Where-Object { $_.ToString().Trim() } | Select-Object -First 1)
    if ($remoteLine.Count -eq 0) { throw "Origin does not have branch $branch" }
    $remoteSha = ($remoteLine[0].ToString().Trim() -split "\s+")[0]
    if ($remoteSha -ne $headSha) {
        throw "Candidate HEAD $headSha is not the published origin/$branch tip $remoteSha"
    }
    Write-Log "Candidate verified clean and published: $headSha ($branch)"

    $existing = @(& $script:DockerExe ps -a -q --filter "label=com.docker.compose.project=$($script:ProjectName)" 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Could not inspect existing Docker containers" }
    if (@($existing | Where-Object { $_.ToString().Trim() }).Count -ne 0) {
        throw "Pre-existing containers belong to $($script:ProjectName); refusing to reuse or delete them"
    }
    foreach ($volumeName in @($script:PgVolume, $script:RedisVolume)) {
        $previousPreference = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            & $script:DockerExe volume inspect $volumeName *> $null
            $exists = ($LASTEXITCODE -eq 0)
        }
        finally {
            $ErrorActionPreference = $previousPreference
        }
        if ($exists) {
            throw "Run-specific volume already exists: $volumeName; refusing to reuse or delete it"
        }
    }
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $script:DockerExe network inspect $script:NetworkName *> $null
        $networkExists = ($LASTEXITCODE -eq 0)
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($networkExists) {
        throw "Run-specific isolated test network already exists: $($script:NetworkName); refusing to reuse or delete it"
    }
    $reservedPorts = @(55432, 56479, 58001, 13001)
    $tcpCommand = Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue
    if ($tcpCommand) {
        $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $reservedPorts -contains [int]$_.LocalPort })
        if ($listeners.Count -gt 0) {
            $busy = ($listeners | ForEach-Object { [string]$_.LocalPort } | Sort-Object -Unique) -join ", "
            throw "Reserved acceptance port(s) already listening: $busy"
        }
    }
    else {
        $netstat = @(& netstat -ano 2>&1)
        if ($LASTEXITCODE -ne 0) { throw "Could not verify reserved ports are free" }
        foreach ($port in $reservedPorts) {
            foreach ($line in $netstat) {
                if (([string]$line) -match ("^\s*TCP\s+\S+:" + $port + "\s+\S+\s+LISTENING\s+")) {
                    throw "Reserved acceptance port already listening: $port"
                }
            }
        }
    }

    $passwords = @{
        postgres = New-HexSecret 32
        app = New-HexSecret 32
        migrate = New-HexSecret 32
        redis = New-HexSecret 32
    }
    if (@($passwords.Values | Sort-Object -Unique).Count -ne $passwords.Count) {
        throw "Generated synthetic credentials were not distinct"
    }
    $envLines = @(
        "VIVIDGEN_TEST_INSTANCE_ID=$instanceId",
        "VIVIDGEN_TEST_COMPOSE_PROJECT=$($script:ProjectName)",
        "VIVIDGEN_TEST_DB_PASSWORD=$($passwords.postgres)",
        "VIVIDGEN_TEST_APP_PASSWORD=$($passwords.app)",
        "VIVIDGEN_TEST_MIGRATE_PASSWORD=$($passwords.migrate)",
        "VIVIDGEN_TEST_REDIS_PASSWORD=$($passwords.redis)"
    )
    Write-CredentialFileExclusive $envFile $envLines
    $envFileCreated = $true
    Write-Log "Reserved run-specific synthetic runtime env: $envFile"

    # Override any stale host VIVIDGEN_TEST_* values so Compose interpolation
    # and host verification use the same freshly generated synthetic secrets.
    Set-HostEnv "VIVIDGEN_TEST_DB_PASSWORD" $passwords.postgres
    Set-HostEnv "VIVIDGEN_TEST_APP_PASSWORD" $passwords.app
    Set-HostEnv "VIVIDGEN_TEST_MIGRATE_PASSWORD" $passwords.migrate
    Set-HostEnv "VIVIDGEN_TEST_REDIS_PASSWORD" $passwords.redis
    Set-HostEnv "APP_ENV" "test"
    Set-HostEnv "VIVIDGEN_TEST_INSTANCE_ID" $instanceId
    Set-HostEnv "VIVIDGEN_EXPECTED_TEST_INSTANCE_ID" $instanceId
    Set-HostEnv "VIVIDGEN_TEST_COMPOSE_PROJECT" $script:ProjectName
    Set-HostEnv "VIVIDGEN_TEST_EXTERNAL_EFFECTS_DISABLED" "true"
    Set-HostEnv "VIVIDGEN_TEST_PYTHON" $pythonExe
    Set-HostEnv "PLAYWRIGHT_BASE_URL" "http://127.0.0.1:13001"
    Set-HostEnv "PLAYWRIGHT_E2E" "1"
    Set-HostEnv "E2E_EDITOR_PROJECT_ID" "proj_e2e_editor_fixture"
    Set-HostEnv "E2E_EDITOR_EMAIL" "e2e.editor@example.test"
    Set-HostEnv "E2E_EDITOR_PASSWORD" "e2e-editor-pass-2026"

    $composeBase = @("compose", "-p", $script:ProjectName, "-f", $composeFile, "--env-file", $envFile, "--profile", "test-runner")
    Invoke-Checked "compose config validation" $script:DockerExe ($composeBase + @("config", "--quiet"))
    Write-StageReceipt "preflight"

    Write-Log "PHASE build production/test images"
    Invoke-Checked "build backend and frontend production-mode images" $script:DockerExe ($composeBase + @("build", "test-api", "test-migrate-auth", "test-frontend"))
    Write-StageReceipt "build"

    Write-Log "PHASE start isolated infrastructure"
    Invoke-Checked "start supervised postgres/redis" $script:DockerExe ($composeBase + @("up", "-d", "--no-build", "test-postgres", "test-redis"))
    # Record what exists immediately after startup so a health-check or
    # migration failure still cleans up only the containers this run created.
    Register-OwnedContainers "after infrastructure start"
    Wait-ServiceHealthy "test-postgres" 180
    Wait-ServiceHealthy "test-redis" 120
    Invoke-Checked "verify infrastructure isolation" $pythonExe @($verifierPath, "--infrastructure-only")

    # Ownership must be proven BEFORE migrations, fixtures or any application
    # database write. Migrations run in `docker compose run` against the database
    # this run created, so the identity check gates them.
    Assert-RunResourceOwnership "before migrations"
    $postgresId = Get-ProjectContainerId "test-postgres"
    $redisId = Get-ProjectContainerId "test-redis"
    Invoke-ContainerAppIdentity $postgresId $instanceId $passwords.app
    Invoke-ContainerRedisIdentity $redisId $instanceId $passwords.redis
    Write-StageReceipt "infrastructure"

    Write-Log "PHASE migrations and authority readback"
    Invoke-Checked "apply Alembic core migrations" $script:DockerExe ($composeBase + @("run", "--rm", "--no-deps", "test-migrate-core"))
    Invoke-Checked "apply Prisma auth migrations" $script:DockerExe ($composeBase + @("run", "--rm", "--no-deps", "test-migrate-auth"))
    Invoke-Checked "read Alembic heads" $script:DockerExe ($composeBase + @("run", "--rm", "--no-deps", "test-migrate-core", "alembic", "heads"))
    $expectedHeads = @()
    foreach ($line in $script:LastOutput) {
        $match = [regex]::Match(([string]$line).Trim(), "^([^\s]+)\s+\(head\)")
        if ($match.Success) { $expectedHeads += $match.Groups[1].Value }
    }
    if ($expectedHeads.Count -eq 0) { throw "Could not parse Alembic head revision" }
    Invoke-Checked "read Prisma migration status" $script:DockerExe ($composeBase + @("run", "--rm", "--no-deps", "test-migrate-auth", "node", "node_modules/prisma/build/index.js", "migrate", "status"))
    $prismaStatus = ($script:LastOutput -join " ")
    if ($prismaStatus -notmatch "up to date") {
        throw "Prisma migrate status did not report the schema up to date"
    }

    $postgresId = Get-ProjectContainerId "test-postgres"
    Invoke-ContainerPsql "readback roles" $postgresId "SELECT rolname || '|' || rolsuper::text || '|' || rolcreatedb::text || '|' || rolcreaterole::text || '|' || rolreplication::text || '|' || rolcanlogin::text FROM pg_roles WHERE rolname IN ('vividgen_migrate','vividgen_app') ORDER BY rolname;"
    $roleRows = @($script:LastOutput)
    if ($roleRows.Count -ne 2) { throw "Expected two isolated authority roles, found $($roleRows.Count)" }
    foreach ($row in $roleRows) {
        $parts = ([string]$row) -split "\|"
        if ($parts.Count -ne 6 -or $parts[1] -ne "false" -or $parts[2] -ne "false" -or $parts[3] -ne "false" -or $parts[4] -ne "false" -or $parts[5] -ne "true") {
            throw "Role attributes are not contained non-superuser LOGIN roles: $row"
        }
    }
    Invoke-ContainerPsql "readback database owners" $postgresId "SELECT d.datname || '|' || pg_get_userbyid(d.datdba) FROM pg_database d WHERE d.datname = 'vividgen_p0_test'; SELECT n.nspname || '|' || pg_get_userbyid(n.nspowner) FROM pg_namespace n WHERE n.nspname IN ('core','auth') ORDER BY n.nspname;"
    $ownerRows = @($script:LastOutput)
    Assert-Readback "database owner" $ownerRows[0] "vividgen_p0_test|vividgen_migrate"
    Assert-Readback "auth schema owner" $ownerRows[1] "auth|vividgen_migrate"
    Assert-Readback "core schema owner" $ownerRows[2] "core|vividgen_migrate"
    Invoke-ContainerPsql "readback app privileges" $postgresId "SELECT has_database_privilege('vividgen_app','vividgen_p0_test','CREATE')::text || '|' || has_schema_privilege('vividgen_app','core','CREATE')::text || '|' || has_schema_privilege('vividgen_app','auth','CREATE')::text || '|' || has_schema_privilege('vividgen_app','core','USAGE')::text || '|' || has_schema_privilege('vividgen_app','auth','USAGE')::text || '|' || has_table_privilege('vividgen_app','core.project','SELECT')::text || '|' || has_table_privilege('vividgen_app','core.project','INSERT')::text || '|' || has_table_privilege('vividgen_app','auth.`"user`"','SELECT')::text || '|' || has_table_privilege('vividgen_app','auth.`"user`"','INSERT')::text || '|' || has_table_privilege('vividgen_app','auth.`"user`"','UPDATE')::text || '|' || has_table_privilege('vividgen_app','core.project','TRUNCATE')::text;"
    Assert-Readback "app privileges" (@($script:LastOutput) -join "") "false|false|false|true|true|true|true|true|true|true|false"
    Invoke-ContainerPsql "readback table owner" $postgresId "SELECT tablename || '|' || tableowner FROM pg_tables WHERE schemaname = 'auth' AND tablename = 'user';"
    Assert-Readback "auth.user owner" (@($script:LastOutput) -join "") "user|vividgen_migrate"
    Invoke-ContainerPsql "readback core alembic revision" $postgresId "SELECT version_num FROM core.alembic_version ORDER BY version_num;"
    $appliedHeads = @($script:LastOutput | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ } | Sort-Object)
    $sortedExpectedHeads = @($expectedHeads | Sort-Object -Unique)
    if (($appliedHeads -join ",") -ne ($sortedExpectedHeads -join ",")) {
        throw "Core Alembic readback mismatch: expected '$($sortedExpectedHeads -join ',')', got '$($appliedHeads -join ',')'"
    }
    Invoke-ContainerPsql "readback prisma migrations" $postgresId "SELECT count(*)::text FROM auth._prisma_migrations; SELECT count(*)::text FROM auth._prisma_migrations WHERE finished_at IS NULL OR rolled_back_at IS NOT NULL; SELECT (to_regclass('auth.`"user`"') IS NOT NULL)::text;"
    $prismaRows = @($script:LastOutput)
    if ([int]$prismaRows[0] -le 0) { throw "No Prisma auth migrations were recorded" }
    Assert-Readback "prisma failed migrations" $prismaRows[1] "0"
    Assert-Readback "auth.user exists" $prismaRows[2] "true"
    Write-StageReceipt "migrations"

    Write-Log "PHASE start production-mode app runtime"
    Invoke-Checked "start api/worker/frontend" $script:DockerExe ($composeBase + @("up", "-d", "--no-build", "--no-deps", "test-api", "test-worker", "test-frontend"))
    # Record exactly what this run created so cleanup can refuse anything else.
    Register-OwnedContainers "after application start"
    if (@($script:OwnedContainerIds).Count -eq 0) { throw "No isolated containers were recorded after startup" }
    Wait-ServiceHealthy "test-api" 180
    Wait-ServiceHealthy "test-frontend" 240
    Wait-ServiceRunning "test-worker" 60
    Invoke-Checked "verify full docker isolation topology" $pythonExe @($verifierPath)

    try {
        $live = Invoke-RestMethod -Uri "http://127.0.0.1:58001/health/live" -Method Get -TimeoutSec 15
        $liveJson = $live | ConvertTo-Json -Compress
        Write-Log "Backend health/live response: $liveJson"
    }
    catch {
        throw "Backend /health/live did not respond on its approved loopback target"
    }
    try {
        $isolation = Invoke-RestMethod -Uri "http://127.0.0.1:13001/api/test-isolation" -Method Get -TimeoutSec 20
    }
    catch {
        throw "Frontend /api/test-isolation did not respond on its approved loopback target"
    }
    if (-not $isolation.isolated -or $isolation.instance_id -ne $instanceId) {
        throw "Frontend/backend live database isolation identity did not match the generated instance"
    }
    $script:PhaseResults += [pscustomobject]@{ label = "live isolation endpoint identity"; exit_code = 0 }
    Write-Log "Frontend/backend live database isolation identity confirmed"

    Assert-RunResourceOwnership "before application writes"
    Write-StageReceipt "runtime"

    Write-Log "PHASE recovered backend tests"
    # The complete maintained inventory, not a hand-picked subset: recovered
    # interruption/ledger regressions, the PostgreSQL integration tree, and
    # every non-database unit test (which covers the focused cohorts below).
    $runnerTestArgs = @(
        "tests/integration_recovered",
        "tests/integration",
        "tests/test_scheduler_refund_fairness.py",
        "tests/test_scheduler_sweep.py",
        "tests/test_provider_cancellation_job.py",
        "tests/test_dubbing_admission_refusal.py",
        "tests/test_isolated_test_environment.py"
    )
    $recoveredResultsPath = Join-Path $evidenceDir "pytest-results-recovered.json"
    $evidenceMount = ($evidenceDir -replace '\\', '/') + ':/evidence'
    $runnerCommand = @("run", "--rm", "--no-deps", "-v", $evidenceMount,
        "-e", "VIVIDGEN_TEST_DOCKER_PREFLIGHT=host-verified",
        "-e", "VIVIDGEN_PYTEST_RESULTS_JSON=/evidence/pytest-results-recovered.json",
        "test-runner", "python", "-m", "pytest", "-p", "app.testing.pytest_result_recorder", "-v", "--color=no") + $runnerTestArgs
    Invoke-Checked "isolated backend recovered tests" $script:DockerExe ($composeBase + $runnerCommand)
    [void](Assert-PytestSummary "isolated backend recovered tests")
    if (-not (Test-Path -LiteralPath $recoveredResultsPath)) {
        throw "Recovered backend test run emitted no structured pytest results"
    }

    Write-Log "PHASE backend unit tests"
    $unitResultsPath = Join-Path $evidenceDir "pytest-results-unit.json"
    $unitTestArgs = @(
        "run", "--rm", "--no-deps", "-v", $evidenceMount,
        "-e", "VIVIDGEN_TEST_DOCKER_PREFLIGHT=host-verified",
        "-e", "VIVIDGEN_PYTEST_RESULTS_JSON=/evidence/pytest-results-unit.json",
        "test-runner", "python", "-m", "pytest", "-p", "app.testing.pytest_result_recorder", "-v", "--color=no",
        "tests", "--ignore=tests/integration", "--ignore=tests/integration_recovered"
    )
    Invoke-Checked "isolated backend unit tests" $script:DockerExe ($composeBase + $unitTestArgs)
    [void](Assert-PytestSummary "isolated backend unit tests")
    if (-not (Test-Path -LiteralPath $unitResultsPath)) {
        throw "Backend unit test run emitted no structured pytest results"
    }

    # Exact-inventory proof: a positive pass count does not show *which* tests
    # ran, and a complete verdict must not be possible after omitting a tree.
    $collectArgs = @(
        "run", "--rm", "--no-deps", "-e", "VIVIDGEN_TEST_DOCKER_PREFLIGHT=host-verified",
        "test-runner", "python", "-m", "pytest", "--collect-only", "-q",
        "tests"
    )
    Invoke-Checked "collect mandatory pytest inventory" $script:DockerExe ($composeBase + $collectArgs)
    $collectedTestIds = @(Get-PytestCollectedIds -Lines $script:LastOutput)
    if ($collectedTestIds.Count -eq 0) { throw "Mandatory pytest inventory contains no test identifiers" }
    $collectedPath = Join-Path $evidenceDir "pytest-collected.txt"
    [System.IO.File]::WriteAllLines($collectedPath, $collectedTestIds, (New-Object System.Text.UTF8Encoding($false)))
    Write-Log "Mandatory pytest inventory recorded ($($collectedTestIds.Count) identifier(s)): $collectedPath"
    if (-not (Test-Path -LiteralPath $collectedPath)) { throw "Mandatory pytest inventory receipt was not saved" }
    $recoveredReport = Join-Path $evidenceDir "pytest-results-recovered.json"
    $unitReport = Join-Path $evidenceDir "pytest-results-unit.json"
    if (-not (Test-Path -LiteralPath $recoveredReport) -or -not (Test-Path -LiteralPath $unitReport)) {
        throw "Structured pytest result receipts were not saved"
    }
    Write-StageReceipt "backend-tests"

    if (-not $SkipBrowser) {
        Write-Log "PHASE seed editor browser fixture"
        $fixtureSeedAttempted = $true
        Invoke-Checked "seed isolated editor fixture" $nodeExe @("--experimental-strip-types", $seedScript)

        Write-Log "PHASE host Playwright acceptance"
        $playwrightJson = Join-Path $evidenceDir "playwright-report.json"
        Push-Location $frontendDir
        try {
            Invoke-Checked "host Playwright browser suite" $npmExe `
                @("run", "test:e2e", "--", "--reporter=json") `
                -EnvOverrides @{ PLAYWRIGHT_JSON_OUTPUT_NAME = $playwrightJson }
        }
        finally {
            Pop-Location
        }
        [void](Read-PlaywrightVerdict $playwrightJson)
        Write-StageReceipt "browser"
    }
    else {
        Write-Log "Browser phase skipped by -SkipBrowser: this run is PARTIAL, not acceptance"
    }

    if ($SkipBrowser) {
        # A diagnostic run must never present itself as a complete verdict.
        $script:FinalStatus = "partial"
        Write-Log "Acceptance runner finished as PARTIAL (browser phase skipped)"
    }
    elseif ($KeepRuntime) {
        $script:FinalStatus = "partial"
        Write-Log "Acceptance runner finished as PARTIAL (-KeepRuntime left the isolated runtime running)"
    }
    else {
        $script:FinalStatus = "passed"
        Write-Log "Acceptance runner completed successfully"
    }
}
catch {
    $script:FinalStatus = "failed"
    $script:FinalError = $_.Exception.Message
    Write-Log ("FAILED: " + $script:FinalError)
}
finally {
    Write-Log "PHASE cleanup"

    if ($fixtureSeedAttempted -and -not $fixtureCleanSucceeded) {
        try {
            Invoke-Checked "clean isolated editor fixture" $nodeExe @("--experimental-strip-types", $seedScript, "--clean")
            $fixtureCleanSucceeded = $true
        }
        catch {
            $script:CleanupNotes += ("fixture cleanup failed: " + $_.Exception.Message)
            Write-Log ("CLEANUP WARNING: " + $_.Exception.Message)
        }
    }

    $cleanupSucceeded = $false
    if ($envFileCreated -and -not $KeepRuntime) {
        $composeBase = @("compose", "-p", $script:ProjectName, "-f", $composeFile, "--env-file", $envFile, "--profile", "test-runner")
        try {
            # Ownership is proven before anything is removed; a refusal here
            # leaves the runtime intact and is reported, never silently skipped.
            Register-OwnedContainers "before cleanup ownership check"
            if (Assert-CleanupOwnership) {
                Invoke-Checked "remove owned isolated runtime" $script:DockerExe ($composeBase + @("down", "--volumes", "--remove-orphans"))
                $script:CleanupNotes += "run-owned runtime removed"
            }
            else {
                $script:CleanupNotes += "no run-owned containers to remove"
            }
            Assert-RunResourcesRemoved "after cleanup"
            $cleanupSucceeded = $true
            if ($script:FinalStatus -eq "passed") {
                Write-StageReceipt "cleanup"
            }
        }
        catch {
            $script:CleanupNotes += ("runtime cleanup refused/failed: " + $_.Exception.Message)
            Write-Log ("CLEANUP WARNING: " + $_.Exception.Message)
            $script:FinalStatus = "failed"
            $script:FinalError = "cleanup failure: " + $_.Exception.Message
        }
    }
    elseif ($KeepRuntime) {
        Write-Log "-KeepRuntime set; isolated project left running and $envFile retained"
    }

    Restore-HostEnv

    if ($envFileCreated -and -not $KeepRuntime) {
        Remove-Item -LiteralPath $envFile -Force -ErrorAction SilentlyContinue
    }

    $summaryPath = Join-Path $evidenceDir "summary.json"
    $stagingPath = Join-Path $evidenceDir "summary.staging.json"
    $recoveredReport = Join-Path $evidenceDir "pytest-results-recovered.json"
    $unitReport = Join-Path $evidenceDir "pytest-results-unit.json"
    try {
        if ($script:FinalStatus -eq "passed" -and -not $SkipBrowser -and -not $KeepRuntime -and $cleanupSucceeded) {
            # Stage the claim. Only the tested policy validates every mandatory
            # receipt (including structured pytest results and all stage
            # receipts) and then atomically publishes summary.json.
            $stagingPayload = New-EvidenceSummaryObject "passed"
            [void](Write-JsonAtomically $stagingPath $stagingPayload)
            Write-Log "Staging summary written: $stagingPath"
            $receiptArgs = @("-m", "app.testing.acceptance_verdict",
                "--playwright", (Join-Path $evidenceDir "playwright-report.json"),
                "--required-spec", "editor.spec.ts", "--required-spec", "library.spec.ts",
                "--required-project", "chromium",
                "--pytest-inventory", (Join-Path $evidenceDir "pytest-collected.txt"),
                "--pytest-results", $recoveredReport,
                "--pytest-results", $unitReport,
                "--receipts-dir", $evidenceDir,
                "--candidate", $headSha, "--run-id", $script:RunId,
                "--publish-complete")
            Push-Location (Join-Path $repoRoot "backend")
            try {
                Invoke-Checked "final evidence receipt validation and atomic publication" $pythonExe $receiptArgs
            }
            finally {
                Pop-Location
            }
            if (-not (Test-Path -LiteralPath $summaryPath)) {
                throw "Final acceptance receipt was not atomically published"
            }
            if (Test-Path -LiteralPath $stagingPath) {
                throw "Staging receipt remained after publication"
            }
            Write-Log "Final evidence summary published: $summaryPath"
        }
        else {
            $nonCompleteStatus = if ($script:FinalStatus -eq "passed") { "partial" } else { $script:FinalStatus }
            $payload = New-EvidenceSummaryObject $nonCompleteStatus
            [void](Write-JsonAtomically $summaryPath $payload)
            Write-Log "Non-complete evidence summary written: $summaryPath"
        }
    }
    catch {
        # Evidence is mandatory: a failed or unverifiable receipt can never be
        # reported as acceptance. Never leave a staging complete claim behind.
        $script:FinalStatus = "failed"
        $script:FinalError = "evidence failure: " + $_.Exception.Message
        Write-Host ("Failed to write/validate mandatory evidence: " + $_.Exception.Message)
        Write-Log ("EVIDENCE FAILURE: " + $_.Exception.Message)
        try {
            Remove-Item -LiteralPath $stagingPath -Force -ErrorAction SilentlyContinue
            [void](Write-JsonAtomically $summaryPath (New-EvidenceSummaryObject "failed"))
            Write-Log "Failed evidence summary written: $summaryPath"
        }
        catch {
            Write-Host ("Failed to persist failed evidence summary: " + $_.Exception.Message)
            Write-Log ("EVIDENCE FAILURE: " + $_.Exception.Message)
        }
    }
}

if ($script:FinalStatus -eq "partial") {
    # Distinct from failure: the run is valid evidence for what it covered, but
    # it is explicitly not a composed acceptance verdict.
    exit 2
}
if ($script:FinalStatus -ne "passed") {
    exit 1
}
exit 0
