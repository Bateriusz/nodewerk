#!/usr/bin/env pwsh
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path,
    [string]$ToolsRoot = "C:\Tools",
    [string]$ProvenancePath = "",
    [string]$DownloadCacheRoot = $env:NW01_DOWNLOAD_CACHE,
    [switch]$SkipLlvm,
    [switch]$Ci,
    [switch]$ProfileTimings
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if (-not $IsWindows) {
    Write-Error "NW-01 Full-host bootstrap is Windows-only. Do not run it on a CleanSystem target."
    exit 1
}

$env:NW_TOOLS_ROOT = $ToolsRoot
Import-Module (Join-Path $PSScriptRoot "Nw01.Windows.psm1") -Force
$contract = Get-NwToolchainContract -RepoRoot $RepoRoot
$sources = Get-NwProvisioningSources -RepoRoot $RepoRoot
$visualStudio = Get-NwVisualStudioSelection -RepoRoot $RepoRoot
$retry = $sources.download_retry
New-Item -ItemType Directory -Force -Path $ToolsRoot | Out-Null
$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) "nodewerk-nw01-bootstrap"
New-Item -ItemType Directory -Force -Path $tempRoot | Out-Null
if (-not [string]::IsNullOrWhiteSpace($DownloadCacheRoot)) {
    $DownloadCacheRoot = [System.IO.Path]::GetFullPath($DownloadCacheRoot)
    New-Item -ItemType Directory -Force -Path $DownloadCacheRoot | Out-Null
}

$git = Get-Command git -ErrorAction Stop
$sourceCommit = (& $git.Source -C $RepoRoot rev-parse HEAD 2>$null | Select-Object -First 1)
$sourceCommit = ([string]$sourceCommit).Trim()
if ($sourceCommit -notmatch '^[0-9a-fA-F]{40}$') {
    throw "Unable to resolve repository HEAD for bootstrap provenance."
}

$provenance = [ordered]@{
    schema_version = "1"
    generated_at_utc = [DateTime]::UtcNow.ToString("o")
    source_commit = $sourceCommit
    visual_studio = [ordered]@{
        vcvars_version = $visualStudio.VcVarsVersion
        windows_sdk_version = $visualStudio.WindowsSdkVersion
        components = @($visualStudio.Components)
    }
    tools = [ordered]@{}
}

# Timing is diagnostic only. Local/physical bootstrap retains its existing interface.
function Measure-CiProvision([string]$Name, [scriptblock]$Operation) {
    if (-not $ProfileTimings -or -not $Ci -or [string]::IsNullOrWhiteSpace($env:RUNNER_TEMP)) {
        & $Operation
        return
    }

    $watch = [Diagnostics.Stopwatch]::StartNew()
    $status = "error"
    try {
        & $Operation
        $status = "ok"
    } finally {
        $watch.Stop()
        try {
            $directory = Join-Path $env:RUNNER_TEMP "ci-profile"
            [void][IO.Directory]::CreateDirectory($directory)
            $record = [ordered]@{
                version = 1
                stage = $Name
                kind = "provisioning"
                seconds = [Math]::Round($watch.Elapsed.TotalSeconds, 6)
                status = $status
            }
            $file = Join-Path $directory "toolchain-provisioning-$PID.jsonl"
            [IO.File]::AppendAllText($file, (($record | ConvertTo-Json -Compress) + "`n"))
        } catch {
            Write-Warning "[CI-PROFILE] provisioning timings unavailable"
        }
    }
}

function Record-Selection([string]$Name, [string]$Expected, [string]$Executable, [string]$Source) {
    $provenance.tools[$Name] = [ordered]@{
        expected_version = $Expected
        executable = $Executable
        source = $Source
    }
    Write-Host ("[NW-BOOTSTRAP] {0} {1}: {2} ({3})" -f $Name, $Expected, $Executable, $Source)
}

function Find-Exact([string]$Name, [string]$Tool, [string]$Expected, [string[]]$Candidates) {
    return Find-NwExactCommand -Name $Name -Tool $Tool -Expected $Expected -AdditionalCandidates $Candidates
}

function Get-PinnedPayload(
    [string]$Name,
    [string]$Uri,
    [string]$Sha256,
    [string]$FileName,
    [scriptblock]$FallbackProbe
) {
    $cacheEnabled = -not [string]::IsNullOrWhiteSpace($DownloadCacheRoot)
    $payloadPath = if ($cacheEnabled) {
        Join-Path $DownloadCacheRoot $FileName
    } else {
        Join-Path $tempRoot $FileName
    }

    if (Test-Path -LiteralPath $payloadPath -PathType Leaf) {
        try {
            Assert-NwSha256 -Path $payloadPath -Expected $Sha256
            Write-Host "[NW-BOOTSTRAP] CACHE_HIT $Name $payloadPath"
            return [pscustomobject]@{
                Path = $payloadPath
                CacheHit = $true
                FallbackUsed = $false
                FallbackValue = $null
            }
        } catch {
            Write-Host "[NW-BOOTSTRAP] CACHE_INVALID $Name $payloadPath"
            Remove-Item -LiteralPath $payloadPath -Force -ErrorAction SilentlyContinue
        }
    }

    $download = Invoke-NwDownloadWithFallback -Name $Name -Uri $Uri -OutFile $payloadPath -RetryPolicy $retry -FallbackProbe $FallbackProbe
    if ($download.FallbackUsed) {
        return [pscustomobject]@{
            Path = $null
            CacheHit = $false
            FallbackUsed = $true
            FallbackValue = $download.FallbackValue
        }
    }
    Assert-NwSha256 -Path $payloadPath -Expected $Sha256
    Write-Host "[NW-BOOTSTRAP] CACHE_MISS $Name $payloadPath"
    return [pscustomobject]@{
        Path = $payloadPath
        CacheHit = $false
        FallbackUsed = $false
        FallbackValue = $null
    }
}

function Ensure-ZipTool(
    [string]$Name,
    [string]$Command,
    [string]$Tool,
    [string]$Expected,
    [string]$Uri,
    [string]$Sha256,
    [string]$InstallRoot,
    [string]$ExecutableRelative,
    [string]$PathRelative
) {
    $candidate = Join-Path $InstallRoot $ExecutableRelative
    $exact = Find-Exact $Command $Tool $Expected @($candidate)
    if ($exact) {
        Record-Selection $Name $Expected $exact "preinstalled-exact"
        return (Split-Path -Parent $exact)
    }

    $probeCommand = $Command
    $probeTool = $Tool
    $probeExpected = $Expected
    $probeCandidate = $candidate
    $findExact = ${function:Find-NwExactCommand}
    $fallbackProbe = {
        & $findExact -Name $probeCommand -Tool $probeTool -Expected $probeExpected -AdditionalCandidates @($probeCandidate)
    }.GetNewClosure()
    $payloadName = ("{0}.zip" -f ($Name -replace '[^A-Za-z0-9_.-]', '_'))
    $download = Get-PinnedPayload -Name $Name -Uri $Uri -Sha256 $Sha256 -FileName $payloadName -FallbackProbe $fallbackProbe
    $archive = [string]$download.Path
    if ($download.FallbackUsed) {
        $found = [string]$download.FallbackValue
        Record-Selection $Name $Expected $found "runner-preinstalled-after-transient-download-failure"
        return (Split-Path -Parent $found)
    }

    # A completed download is trusted only after the pinned digest matches. Integrity
    # failures are hard failures and never enter the runner-fallback path.
    Assert-NwSha256 -Path $archive -Expected $Sha256
    if (Test-Path $InstallRoot) { Remove-Item -Recurse -Force $InstallRoot }
    New-Item -ItemType Directory -Force -Path $InstallRoot | Out-Null
    Expand-Archive -Path $archive -DestinationPath $InstallRoot -Force
    $installedExe = Join-Path $InstallRoot $ExecutableRelative
    Assert-NwExactToolVersion -Tool $Tool -Executable $installedExe -Expected $Expected -Label "$Name archive installed" -RepoRoot $RepoRoot
    $payloadSource = if ($download.CacheHit) { "cached-pinned-artifact" } else { "downloaded-pinned-artifact" }
    Record-Selection $Name $Expected $installedExe $payloadSource
    return (Join-Path $InstallRoot $PathRelative)
}

function Ensure-Llvm {
    $pair = Get-NwExactLlvmPair -RepoRoot $RepoRoot
    if ($null -eq $pair) {
        throw "Install official LLVM $($contract.LlvmVersion) x64 in Program Files or the pinned local root; both compiler/linker publisher hashes and exact banners must match. No LLVM installer is run by bootstrap."
    }
    Record-Selection "LLVM clang-cl/lld-link" $contract.LlvmVersion $pair.ClangExecutable "preinstalled-exact"
    $provenance.tools["LLVM clang-cl/lld-link"]["linker_executable"] = $pair.LldExecutable
    return $pair.LlvmBin
}

function Ensure-VisualStudio {
    $activated = Import-NwVcVarsEnvironment -WindowsSdkVersion $visualStudio.WindowsSdkVersion -VcVarsVersion $visualStudio.VcVarsVersion -MsvcCompilerVersion $contract.MsvcCompilerVersion -MsvcLinkerVersion $contract.MsvcLinkerVersion -RepoRoot $RepoRoot
    Record-Selection "MSVC/Windows SDK" "$($contract.MsvcCompilerVersion) / $($contract.WindowsSdkVersion)" ((Get-Command cl.exe).Source) "preinstalled-exact"
    $provenance.visual_studio["installation_path"] = $activated.VisualStudioInstall
    $provenance.visual_studio["toolset_package"] = $env:VCToolsVersion.TrimEnd('\')
    $provenance.tools["MSVC/Windows SDK"]["linker_executable"] = (Get-Command link.exe).Source
}

try {
    Measure-CiProvision "toolchain.msvc-sdk" { Ensure-VisualStudio }

    $cmakeUri = Expand-NwTemplate -Template ([string]$sources.cmake.url_template) -Version $contract.CMakeVersion
    $cmakeRoot = Join-Path $ToolsRoot ("CMake-{0}" -f $contract.CMakeVersion)
    $cmakeRel = "cmake-$($contract.CMakeVersion)-windows-x86_64\bin\cmake.exe"
    $cmakeBin = Measure-CiProvision "toolchain.cmake" { Ensure-ZipTool "CMake" "cmake.exe" "cmake" $contract.CMakeVersion $cmakeUri ([string]$sources.cmake.sha256) $cmakeRoot $cmakeRel "cmake-$($contract.CMakeVersion)-windows-x86_64\bin" }

    $ninjaUri = Expand-NwTemplate -Template ([string]$sources.ninja.url_template) -Version $contract.NinjaVersion
    $ninjaRoot = Join-Path $ToolsRoot ("Ninja-{0}" -f $contract.NinjaVersion)
    $ninjaBin = Measure-CiProvision "toolchain.ninja" { Ensure-ZipTool "Ninja" "ninja.exe" "ninja" $contract.NinjaVersion $ninjaUri ([string]$sources.ninja.sha256) $ninjaRoot "ninja.exe" "." }

    $llvmBin = $null
    if (-not $SkipLlvm) {
        $llvmBin = Measure-CiProvision "toolchain.llvm" { Ensure-Llvm }
    } else {
        Write-Host "[NW-BOOTSTRAP] LLVM provisioning skipped for MSVC-only consumer"
        $provenance.tools["LLVM clang-cl/lld-link"] = [ordered]@{
            expected_version = $contract.LlvmVersion
            executable = $null
            source = "not-required-msvc-only"
        }
    }

    $dxcUri = Expand-NwTemplate -Template ([string]$sources.dxc.url_template) -Version $contract.DxcVersion
    $dxcRoot = Join-Path $ToolsRoot ("dxc-{0}" -f $contract.DxcVersion)
    $dxcBin = Measure-CiProvision "toolchain.dxc" { Ensure-ZipTool "DXC" "dxc.exe" "dxc" $contract.DxcVersion $dxcUri ([string]$sources.dxc.sha256) $dxcRoot "bin\x64\dxc.exe" "bin\x64" }

    foreach ($path in @($cmakeBin, $ninjaBin, $llvmBin, $dxcBin)) {
        if (-not [string]::IsNullOrWhiteSpace([string]$path)) {
            Add-NwPathEntry -Path $path -ExportGitHubPath:$Ci
        }
    }

    if ([string]::IsNullOrWhiteSpace($ProvenancePath)) {
        $base = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { Join-Path (Split-Path -Parent $RepoRoot) "nodewerk-evidence" }
        New-Item -ItemType Directory -Force -Path $base | Out-Null
        $shortSha = (& $git.Source -C $RepoRoot rev-parse --short=12 HEAD 2>$null | Select-Object -First 1)
        $sha = ([string]$shortSha).Trim()
        if ([string]::IsNullOrWhiteSpace($sha)) { $sha = "unknown" }
        $stamp = [DateTime]::UtcNow.ToString("yyyyMMdd-HHmmss")
        $ProvenancePath = Join-Path $base "nw01-bootstrap-$sha-$stamp.json"
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $ProvenancePath) | Out-Null
    }
    $provenance | ConvertTo-Json -Depth 6 | Set-Content -Encoding utf8 $ProvenancePath
    Write-Host "[NW-BOOTSTRAP] provenance: $ProvenancePath"
    exit 0
} catch {
    Write-Error "[NW-BOOTSTRAP] $($_.Exception.Message)"
    exit 1
}
