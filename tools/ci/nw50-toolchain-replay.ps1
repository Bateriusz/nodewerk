# Reversible NW-50 design spike. No cross-job transfer or cache publication.
# Deliberately leave the stock VS installation and product build untouched.
[CmdletBinding()]
param([switch]$StockOnly)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or -not $env:RUNNER_TEMP) { throw 'Hosted Windows required' }
Import-Module (Join-Path $PSScriptRoot '../nw01/Nw01.Windows.psm1') -Force
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$contract = Get-NwToolchainContract -RepoRoot $repo
Enter-NwBuildEnvironment -RepoRoot $repo | Out-Null
$original = (Resolve-Path $env:VCToolsInstallDir).Path.TrimEnd('\')
$root = Join-Path $env:RUNNER_TEMP ('nw50-' + [guid]::NewGuid().ToString('N'))
$stage = Join-Path $root 'stage'
$replay = Join-Path $root 'replay'
$archive = Join-Path $root 'toolset.tar'
$timer = [Diagnostics.Stopwatch]::StartNew()
function Measure-Step([string]$Name, [scriptblock]$Action) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    & $Action
    Write-Host ("NW50 {0}_seconds={1:F3}" -f $Name, $sw.Elapsed.TotalSeconds)
}
function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed: $LASTEXITCODE" }
}
function Assert-Tool([string]$Base, [string]$File, [string]$ExpectedHash) {
    $p = Join-Path $Base "bin/Hostx64/x64/$File"
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw "Missing $File" }
    if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne $ExpectedHash) { throw "Hash mismatch: $File" }
    return $p
}
function Invoke-Probe([string]$Compiler, [string]$Linker, [string]$Label) {
    $dir = Join-Path $root $Label
    New-Item -ItemType Directory -Path $dir | Out-Null
    $src = Join-Path $dir 'probe.cpp'
    $obj = Join-Path $dir 'probe.obj'
    $exe = Join-Path $dir 'probe.exe'
    @'
#include <windows.h>
#include <cstdio>
int main() { std::printf("%lu\n", static_cast<unsigned long>(GetCurrentProcessId() != 0)); return 0; }
'@ | Set-Content -LiteralPath $src -Encoding ascii
    Invoke-Checked $Compiler @('/nologo','/c','/W4','/WX','/MT','/std:c++20',"/Fo$obj",$src)
    Invoke-Checked $Linker @('/nologo',"/OUT:$exe",$obj,'kernel32.lib')
    $actual = & $exe
    if ($LASTEXITCODE -ne 0 -or "$actual" -ne '1') { throw "Probe output mismatch: $Label" }
}
try {
    New-Item -ItemType Directory -Path $root | Out-Null
    $cl = (Get-Command cl.exe -ErrorAction Stop).Source
    $link = (Get-Command link.exe -ErrorAction Stop).Source
    $clHash = (Get-FileHash -LiteralPath $cl).Hash
    $linkHash = (Get-FileHash -LiteralPath $link).Hash
    Write-Host "NW50 runner=$env:ImageOS image_version=$env:ImageVersion source=$env:GITHUB_SHA"
    Write-Host "NW50 compiler=$($contract.MsvcCompilerVersion) linker=$($contract.MsvcLinkerVersion) sdk=$env:WindowsSDKVersion"
    Measure-Step baseline { Invoke-Probe $cl $link 'baseline' }
    if ($StockOnly) {
        $provenance = Get-Content -Raw -LiteralPath (Join-Path $env:RUNNER_TEMP 'nw01-bootstrap-provenance.json') | ConvertFrom-Json
        $selection = $provenance.tools.'MSVC/Windows SDK'
        $routes = @('preinstalled-exact', 'modified-existing-vs-instance', 'installed-vs-buildtools-components', 'runner-preinstalled-after-transient-download-failure')
        if ($provenance.source_commit -cne $env:GITHUB_SHA -or $selection.source -cnotin $routes -or
            $selection.expected_version -cne "$($contract.MsvcCompilerVersion) / $($contract.WindowsSdkVersion)" -or
            (Resolve-Path -LiteralPath $selection.executable).Path -ne $cl -or
            $env:WindowsSDKVersion.TrimEnd('\') -cne $contract.WindowsSdkVersion) {
            throw 'Stock provisioning provenance does not match the activated candidate'
        }
        Write-Host "NW50 stock_msvc_route=$($selection.source) cl_sha256=$clHash link_sha256=$linkHash"
        Write-Host 'NW50 PASS stock compile/link/run only; no replay, product export, or cross-run cache claim'
        return
    }
    Measure-Step stage {
        New-Item -ItemType Directory -Path $stage | Out-Null
        foreach ($part in @('bin','include','lib')) {
            Copy-Item -LiteralPath (Join-Path $original $part) -Destination $stage -Recurse
        }
    }
    Measure-Step archive { Invoke-Checked 'tar.exe' @('-cf',$archive,'-C',$stage,'.') }
    Write-Host "NW50 archive_bytes=$((Get-Item -LiteralPath $archive).Length)"
    Remove-Item -LiteralPath $stage -Recurse -Force
    Measure-Step restore {
        New-Item -ItemType Directory -Path $replay | Out-Null
        Invoke-Checked 'tar.exe' @('-xf',$archive,'-C',$replay)
    }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $replayCl = Assert-Tool $replay 'cl.exe' $clHash
    $replayLink = Assert-Tool $replay 'link.exe' $linkHash
    foreach ($name in @('INCLUDE','LIB','LIBPATH')) {
        $value = [Environment]::GetEnvironmentVariable($name)
        $updated = $value.Replace($original, $replay, [StringComparison]::OrdinalIgnoreCase)
        [Environment]::SetEnvironmentVariable($name,$updated)
    }
    # Keep SDK and system utilities; remove the original toolset from PATH.
    $env:Path = ((($env:Path -split ';') | Where-Object {
        -not $_.Trim('"').StartsWith($original,[StringComparison]::OrdinalIgnoreCase)
    }) -join ';')
    $env:Path = (Split-Path -Parent $replayCl) + ';' + $env:Path
    $env:VCToolsInstallDir = $replay + '\'
    foreach ($name in @('INCLUDE','LIB','LIBPATH','Path')) {
        if ([Environment]::GetEnvironmentVariable($name).Contains($original,[StringComparison]::OrdinalIgnoreCase)) { throw "Original toolset remains in $name" }
    }
    if ((Get-Command cl.exe).Source -ne $replayCl -or (Get-Command link.exe).Source -ne $replayLink) { throw 'Replay executable selection mismatch' }
    Write-Host ("NW50 activate_verify_seconds={0:F3}" -f $sw.Elapsed.TotalSeconds)
    Measure-Step replay { Invoke-Probe $replayCl $replayLink 'replay-probe' }
    $bad = $false
    try { Assert-Tool $replay 'cl.exe' ('0' * 64) | Out-Null } catch { $bad = $true }
    if (-not $bad) { throw 'Wrong hash accepted' }
    $bad = $false
    try { Assert-Tool $replay 'missing.exe' $clHash | Out-Null } catch { $bad = $true }
    if (-not $bad) { throw 'Missing executable accepted' }
    Write-Host "NW50 PASS same-host replay only; SDK and installed VS remain present; no fresh-runner or cross-run cache claim"
} finally {
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
    Write-Host ("NW50 total_seconds={0:F3}" -f $timer.Elapsed.TotalSeconds)
}
