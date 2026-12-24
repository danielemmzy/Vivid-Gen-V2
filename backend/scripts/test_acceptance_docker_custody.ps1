#requires -Version 5.1
<#
  Focused regression checks for fail-closed Docker inventory and cleanup
  authority. Uses a fake docker command so daemon/inspect failures are tested
  without touching any real Docker resources.
#>
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $scriptDir "acceptance_docker_custody.ps1")

$root = Join-Path ([System.IO.Path]::GetTempPath()) ("vividgen-custody-test-" + [guid]::NewGuid().ToString("n"))
New-Item -ItemType Directory -Path $root -ErrorAction Stop | Out-Null

$script:ProjectName = "vividgen-accept-run"
$instanceId = "run"
$script:PgVolume = "vividgen-accept-run_pgdata"
$script:RedisVolume = "vividgen-accept-run_redisdata"
$script:NetworkName = "vividgen-accept-run_isolated"
$script:EdgeNetworkName = "vividgen-accept-run_edge"
$script:RunStartedAt = (Get-Date).ToUniversalTime()
$script:OwnedContainerIds = @()
$script:VerifiedContainerIds = @()
$fakeDocker = Join-Path $root "fake-docker.cmd"
$script:DockerExe = $fakeDocker

function Write-Log {
    param([string]$Message)
    # Intentionally quiet in the fake-docker unit test.
}

function Set-FakeDocker {
    param([string[]]$Lines)
    [System.IO.File]::WriteAllText($fakeDocker, (($Lines -join "`r`n") + "`r`n"), (New-Object System.Text.ASCIIEncoding))
}

function Expect-Throws {
    param([scriptblock]$Action, [string]$Expected)
    $threw = $false
    try {
        & $Action
    }
    catch {
        $threw = $true
        if ($_.Exception.Message -notlike "*$Expected*") {
            throw "Wrong failure. Expected [$Expected], got [$($_.Exception.Message)]"
        }
    }
    if (-not $threw) {
        throw "Expected failure containing [$Expected], but the action succeeded"
    }
}

try {
    # 1. A volume inspect failure must throw, not report the volume absent.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="volume" if "%2"=="ls" (echo vividgen-accept-run_pgdata & exit /b 0)',
        'if "%1"=="volume" if "%2"=="inspect" (echo simulated inspect failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    Expect-Throws { Test-RunVolumeOwnershipState $script:PgVolume "test" } "volume inspect failed"

    # 2. A volume inventory/daemon failure must fail closed.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="volume" if "%2"=="ls" (echo simulated daemon permission failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    Expect-Throws { Test-RunVolumeOwnershipState $script:PgVolume "test" } "Docker inventory failed"

    # 3. A network inspect failure must throw, not report the network absent.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="network" if "%2"=="ls" (echo vividgen-accept-run_isolated & exit /b 0)',
        'if "%1"=="network" if "%2"=="inspect" (echo simulated inspect failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    Expect-Throws { Test-RunNetworkOwnershipState "test" } "network inspect failed"

    # 4. A network inventory/daemon failure must fail closed.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="network" if "%2"=="ls" (echo simulated daemon permission failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    Expect-Throws { Test-RunNetworkOwnershipState "test" } "Docker inventory failed"

    # 5. A container inspect failure must throw, not mark the container unowned/absent.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="inspect" (echo simulated inspect failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    Expect-Throws { Get-ContainerOwnershipState "abc123" "test" } "container inspect failed"

    # 6. Cleanup ownership verification fails closed on inspect failure.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="ps" (echo abc123 & exit /b 0)',
        'if "%1"=="inspect" (echo simulated inspect failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    $script:OwnedContainerIds = @("abc123")
    Expect-Throws { Assert-CleanupOwnership } "container inspect failed"

    # 7. Post-cleanup verification fails closed when volume inspect fails even
    #    though container and volume listings succeed.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="ps" exit /b 0',
        'if "%1"=="volume" if "%2"=="ls" (echo vividgen-accept-run_pgdata & exit /b 0)',
        'if "%1"=="volume" if "%2"=="inspect" (echo simulated inspect failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    Expect-Throws { Assert-RunResourcesRemoved "after cleanup" } "volume inspect failed"

    # 8. Post-cleanup verification fails closed when network inventory fails.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="ps" exit /b 0',
        'if "%1"=="volume" if "%2"=="ls" exit /b 0',
        'if "%1"=="network" if "%2"=="ls" (echo simulated daemon failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    Expect-Throws { Assert-RunResourcesRemoved "after cleanup" } "Docker inventory failed"

    # 9. Positive control: successful inventories explicitly confirm absence.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="ps" exit /b 0',
        'if "%1"=="volume" if "%2"=="ls" exit /b 0',
        'if "%1"=="network" if "%2"=="ls" exit /b 0',
        'exit /b 1'
    )
    Assert-RunResourcesRemoved "after cleanup"

    # 10. Preflight absence checks also fail closed on daemon/inventory failure.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="volume" if "%2"=="ls" (echo simulated daemon failure 1>&2 & exit /b 1)',
        'exit /b 1'
    )
    Expect-Throws { Test-RunVolumeOwnershipState $script:PgVolume "preflight" } "Docker inventory failed"

    # 11. Regression: Windows PowerShell 5.1 drops raw double quotes when it
    # builds the command line for a native executable, so a Go template such as
    # '{{index .Config.Labels "name"}}' reaches docker mangled and `docker
    # inspect` exits 64. The ownership proof then fails closed on a healthy
    # container. Every single-quoted inspect template must keep its quotes
    # escaped so the daemon receives a parseable template.
    $custodySource = Get-Content -LiteralPath (Join-Path $scriptDir "acceptance_docker_custody.ps1") -Raw
    $templateLines = @($custodySource -split "`n" | Where-Object { $_ -match "inspect\s+--format" })
    if ($templateLines.Count -eq 0) {
        throw "No inspect --format template lines were found in acceptance_docker_custody.ps1"
    }
    foreach ($line in $templateLines) {
        foreach ($literal in [regex]::Matches($line, "'[^']*'")) {
            $value = $literal.Value
            if ($value.Contains('"') -and -not $value.Contains('\"')) {
                throw "Unescaped double quotes in a PowerShell single-quoted docker template: $value"
            }
        }
    }

    # 12. The host-facing edge network carries its own custody proof: a
    #     non-internal network with this run's labels is owned.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="network" if "%2"=="ls" (echo vividgen-accept-run_edge & exit /b 0)',
        'if "%1"=="network" if "%2"=="inspect" (echo false^|vividgen-accept-run^|run & exit /b 0)',
        'exit /b 1'
    )
    $edge = Test-RunNetworkOwnershipState "test" -Name $script:EdgeNetworkName -ExpectInternal $false
    if (-not $edge.Exists -or -not $edge.Owned) {
        throw "edge network ownership should be accepted: $($edge.Reason)"
    }

    # 13. An edge network that is internal (or foreign) is not accepted.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="network" if "%2"=="ls" (echo vividgen-accept-run_edge & exit /b 0)',
        'if "%1"=="network" if "%2"=="inspect" (echo true^|vividgen-accept-run^|run & exit /b 0)',
        'exit /b 1'
    )
    $edgeWrong = Test-RunNetworkOwnershipState "test" -Name $script:EdgeNetworkName -ExpectInternal $false
    if ($edgeWrong.Owned) { throw "an internal edge network must not count as owned" }

    # 14. Both run-owned networks are tracked for custody.
    $tracked = @(Get-RunNetworkNames)
    if ($tracked.Count -ne 2 -or ($tracked -notcontains $script:EdgeNetworkName) -or ($tracked -notcontains $script:NetworkName)) {
        throw "Expected both run networks to be tracked, got: $($tracked -join ', ')"
    }

    # 15. A leftover edge network is caught by post-cleanup verification.
    Set-FakeDocker @(
        '@echo off',
        'if "%1"=="ps" exit /b 0',
        'if "%1"=="volume" if "%2"=="ls" exit /b 0',
        'if "%1"=="network" if "%2"=="ls" (echo vividgen-accept-run_edge & exit /b 0)',
        'if "%1"=="network" if "%2"=="inspect" (echo false^|vividgen-accept-run^|run & exit /b 0)',
        'exit /b 1'
    )
    Expect-Throws { Assert-RunResourcesRemoved "after cleanup" } "Cleanup left network vividgen-accept-run_edge behind"

    Write-Output "DOCKER_CUSTODY_TESTS_PASS"
}
finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
