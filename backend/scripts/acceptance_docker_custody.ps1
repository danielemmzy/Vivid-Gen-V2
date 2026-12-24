#requires -Version 5.1
<#
.SYNOPSIS
    Fail-closed Docker ownership and cleanup inventory helpers.

.DESCRIPTION
    Imported by run_pc_acceptance.ps1. Every absence claim is made only after a
    successful Docker inventory command explicitly lists the resource as absent.
    Docker daemon, permission or inspect failures throw and never make a resource
    disappear from the cleanup verdict.
#>

function Invoke-DockerInventoryLines {
    param(
        [string[]]$Arguments = @(),
        [string]$Description = "docker inventory"
    )
    if (-not $script:DockerExe) {
        throw "Docker executable is not resolved; cannot run [$Description]"
    }
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $raw = @(& $script:DockerExe @Arguments 2>&1)
        $nativeCode = $LASTEXITCODE
        if ($null -eq $nativeCode) { $nativeCode = 1 }
        $code = [int]$nativeCode
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($code -ne 0) {
        $detail = (@($raw | ForEach-Object {
            $text = if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { [string]$_ }
            $text.Trim()
        } | Where-Object { $_ }) -join "; ")
        if (-not $detail) { $detail = "no diagnostic output" }
        throw "Docker inventory failed during [$Description] with exit code $code ($detail); cannot interpret failure as resource absence"
    }
    return @($raw | ForEach-Object {
        $text = if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.ToString() } else { [string]$_ }
        $text.Trim()
    } | Where-Object { $_ })
}

function Get-ContainerOwnershipState {
    <#
      Positively identify one container: Compose project label, run label,
      run instance id in the container environment, and creation after this
      run started. Inspect failures throw; they are never treated as absence
      or as ownership.
    #>
    param([string]$ContainerId, [string]$Stage)
    if (-not $script:RunStartedAt) {
        throw "Run start time is not recorded; ownership cannot be proven during [$Stage]"
    }
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        # Inner quotes are escaped: Windows PowerShell 5.1 strips raw double
        # quotes when it builds a native command line, which would make docker
        # reject the template and break the ownership proof.
        $labelRaw = @(& $script:DockerExe inspect --format '{{index .Config.Labels \"com.docker.compose.project\"}}|{{index .Config.Labels \"vividgen.acceptance.run\"}}' $ContainerId 2>&1)
        $labelsCode = $LASTEXITCODE
        $envDump = @(& $script:DockerExe inspect --format "{{range .Config.Env}}{{println .}}{{end}}" $ContainerId 2>&1)
        $envCode = $LASTEXITCODE
        $createdRaw = @(& $script:DockerExe inspect --format "{{.Created}}" $ContainerId 2>&1)
        $createdCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($null -eq $labelsCode -or $null -eq $envCode -or $null -eq $createdCode -or $labelsCode -ne 0 -or $envCode -ne 0 -or $createdCode -ne 0) {
        throw "Docker container inspect failed for $ContainerId during [$Stage]; ownership or cleanup state cannot be proven"
    }
    $labels = if ($labelRaw.Count -gt 0) { [string]$labelRaw[0] } else { "" }
    $created = if ($createdRaw.Count -gt 0) { [string]$createdRaw[0] } else { "" }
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
    if (-not $VolumeName) { throw "Volume name is not recorded during [$Stage]" }
    # Absence is only accepted from a successful inventory listing.
    $listed = @(Invoke-DockerInventoryLines -Arguments @("volume", "ls", "-q") -Description "volume list ($Stage)")
    if ($listed -notcontains $VolumeName) {
        return @{
            Exists = $false
            Owned = $false
            Reason = "volume $VolumeName is confirmed absent by successful Docker volume inventory during [$Stage]"
        }
    }
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $labelRaw = @(& $script:DockerExe volume inspect --format '{{index .Labels \"com.docker.compose.project\"}}|{{index .Labels \"vividgen.acceptance.run\"}}' $VolumeName 2>&1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($null -eq $code -or $code -ne 0) {
        throw "Docker volume inspect failed for $VolumeName during [$Stage]; cannot interpret inspection failure as absence or ownership"
    }
    $labels = if ($labelRaw.Count -gt 0) { [string]$labelRaw[0] } else { "" }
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

function Get-RunNetworkNames {
    <#
      Every network this run creates: the internal data network and the
      host-facing edge network that carries the approved loopback ports.
      Both are run-owned and both must prove ownership and absence.
    #>
    $names = @()
    if ($script:NetworkName) { $names += $script:NetworkName }
    if ($script:EdgeNetworkName) { $names += $script:EdgeNetworkName }
    return $names
}

function Test-RunNetworkOwnershipState {
    param([string]$Stage, [string]$Name = "", [bool]$ExpectInternal = $true)
    # Deliberately not named `$networkName`: PowerShell variable names are
    # case-insensitive, so a local named `$networkName` is the same variable as
    # the script-scope `$NetworkName` in dynamic scope, which silently retargets
    # every later custody check at the last network inspected.
    $targetNetwork = if ($Name) { $Name } else { $script:NetworkName }
    if (-not $targetNetwork) { throw "Network name is not recorded during [$Stage]" }
    $listed = @(Invoke-DockerInventoryLines -Arguments @("network", "ls", "--format", "{{.Name}}") -Description "network list ($Stage)")
    if ($listed -notcontains $targetNetwork) {
        return @{
            Exists = $false
            Owned = $false
            Reason = "network $targetNetwork is confirmed absent by successful Docker network inventory during [$Stage]"
        }
    }
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $infoRaw = @(& $script:DockerExe network inspect --format '{{.Internal}}|{{index .Labels \"com.docker.compose.project\"}}|{{index .Labels \"vividgen.acceptance.run\"}}' $targetNetwork 2>&1)
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($null -eq $code -or $code -ne 0) {
        throw "Docker network inspect failed for $targetNetwork during [$Stage]; cannot interpret inspection failure as absence or ownership"
    }
    $info = if ($infoRaw.Count -gt 0) { [string]$infoRaw[0] } else { "" }
    $parts = (([string]$info).Trim()) -split "\|", 3
    $internal = if ($parts.Count -ge 1) { $parts[0] } else { "" }
    $projectLabel = if ($parts.Count -ge 2) { $parts[1] } else { "" }
    $runLabel = if ($parts.Count -ge 3) { $parts[2] } else { "" }
    $internalMatches = (($internal -eq "true") -eq $ExpectInternal)
    $owned = $internalMatches -and ($projectLabel -eq $script:ProjectName) -and ($runLabel -eq $instanceId)
    return @{
        Exists = $true
        Owned = $owned
        Reason = $(if ($owned) { "" } else { "network $targetNetwork internal='$internal' (expected internal=$ExpectInternal) labels project='$projectLabel' run='$runLabel' do not match this run" })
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
    $ids = @(Invoke-DockerInventoryLines -Arguments @("ps", "-a", "-q", "--filter", "label=com.docker.compose.project=$($script:ProjectName)") -Description "run container inventory ($Stage)")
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
    param([string]$Stage, [switch]$RequireEdge)
    if (-not $script:RunStartedAt) { throw "Run start time is not recorded; ownership cannot be proven" }
    $ids = @(Invoke-DockerInventoryLines -Arguments @("ps", "-a", "-q", "--filter", "label=com.docker.compose.project=$($script:ProjectName)") -Description "run container inventory ($Stage)")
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
    foreach ($runNetwork in @(Get-RunNetworkNames)) {
        $isEdgeNetwork = ($runNetwork -eq $script:EdgeNetworkName)
        $expectInternal = -not $isEdgeNetwork
        $network = Test-RunNetworkOwnershipState $Stage -Name $runNetwork -ExpectInternal $expectInternal
        if ($isEdgeNetwork -and -not $RequireEdge) {
            # The host-facing network only exists once the API and frontend
            # have started; before that it must be absent or correctly owned.
            if ($network.Exists -and -not $network.Owned) {
                throw "Refusing [$Stage]: $($network.Reason)"
            }
            continue
        }
        if (-not $network.Exists -or -not $network.Owned) {
            throw "Refusing [$Stage]: $($network.Reason)"
        }
    }
    $script:VerifiedContainerIds = $containerIds
    $networkCount = @(Get-RunNetworkNames).Count
    Write-Log "OWNERSHIP [$Stage]: $($containerIds.Count) container(s), 2 volume(s), $networkCount network(s) proven for run $instanceId"
}

function Assert-CleanupOwnership {
    <#
      Prove every project-labelled container, named volume and the network were
      positively identified as belonging to THIS run before any removal.
    #>
    $current = @(Invoke-DockerInventoryLines -Arguments @("ps", "-a", "-q", "--filter", "label=com.docker.compose.project=$($script:ProjectName)") -Description "cleanup ownership container inventory")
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
    foreach ($runNetwork in @(Get-RunNetworkNames)) {
        $expectInternal = ($runNetwork -ne $script:EdgeNetworkName)
        $network = Test-RunNetworkOwnershipState "before cleanup" -Name $runNetwork -ExpectInternal $expectInternal
        if ($network.Exists) {
            if (-not $network.Owned) { throw "Refusing cleanup: $($network.Reason)" }
            $leftovers += "network:$runNetwork"
        }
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
    # Successful Docker inventory is mandatory. An inspect/list failure throws
    # and can never satisfy this check or yield a passed cleanup receipt.
    $ids = @(Invoke-DockerInventoryLines -Arguments @("ps", "-a", "-q", "--filter", "label=com.docker.compose.project=$($script:ProjectName)") -Description "post-cleanup container inventory ($Stage)")
    $remaining = @($ids | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ })
    if ($remaining.Count -gt 0) {
        throw "Cleanup left $($remaining.Count) project container(s) behind: $($remaining -join ', ')"
    }
    foreach ($volumeName in @($script:PgVolume, $script:RedisVolume)) {
        $volume = Test-RunVolumeOwnershipState $volumeName $Stage
        if ($volume.Exists) { throw "Cleanup left volume $volumeName behind" }
    }
    foreach ($runNetwork in @(Get-RunNetworkNames)) {
        $expectInternal = ($runNetwork -ne $script:EdgeNetworkName)
        $network = Test-RunNetworkOwnershipState $Stage -Name $runNetwork -ExpectInternal $expectInternal
        if ($network.Exists) { throw "Cleanup left network $runNetwork behind" }
    }
    Write-Log "CLEANUP VERIFIED [$Stage]: successful Docker inventory confirms 0 project containers, 0 project volumes, 0 project networks remain ($(@(Get-RunNetworkNames) -join ', '))"
}
