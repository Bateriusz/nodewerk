#!/usr/bin/env pwsh
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path,
    [ValidateSet("", "full", "msvc-only")][string]$FilmTrial = "",
    [switch]$SkipLlvm
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if (-not $IsWindows) {
    Write-Error "NW-01 doctor is Windows-only."
    exit 1
}

Import-Module (Join-Path $PSScriptRoot "Nw01.Windows.psm1") -Force
$activationError = $null
try {
    if ([bool]$SkipLlvm -ne ($FilmTrial -eq "msvc-only")) {
        throw "The scoped LLVM omission requires the explicit MSVC-only hosted film trial."
    }
    # Activation is diagnostic here: any non-exact standalone tool makes
    # Enter-NwBuildEnvironment throw, but doctor still has to render the full
    # expected-versus-detected table before rejecting the host. vcvars is
    # imported before standalone selection, so cl/link/SDK values are populated
    # even when a later exact-version assertion fails.
    try {
        if ($SkipLlvm) {
            Enter-NwBuildEnvironment -RepoRoot $RepoRoot -SkipLlvm | Out-Null
        } else {
            Enter-NwBuildEnvironment -RepoRoot $RepoRoot | Out-Null
        }
    } catch {
        $activationError = $_.Exception.Message
        Write-Warning "[NW-DOCTOR] build-environment activation reported: $($_.Exception.Message)"
    }
    $results = if ($SkipLlvm) {
        @(Get-NwDoctorResults -RepoRoot $RepoRoot -SkipLlvm)
    } else {
        @(Get-NwDoctorResults -RepoRoot $RepoRoot)
    }
    Write-Host ""
    Write-Host "NW-01 pinned toolchain doctor"
    Write-Host "-----------------------------"
    foreach ($row in $results) {
        $status = if ($row.Pass) { "PASS" } else { "FAIL" }
        Write-Host ("{0,-14} expected={1,-16} {2}  detected={3}" -f $row.Name, $row.Expected, $status, $row.Detected)
    }
    $failures = @($results | Where-Object { -not $_.Pass })
    if ($failures.Count -gt 0) {
        $details = @($failures | ForEach-Object { "$($_.Name) expected=$($_.Expected) detected=$($_.Detected)" })
        Write-Error "NW-01 doctor found $($failures.Count) pinned toolchain mismatch(es): $($details -join '; ')"
        exit 1
    }
    if ($null -ne $activationError) {
        Write-Error "NW-01 doctor could not activate the exact build environment: $activationError"
        exit 1
    }
    if ($FilmTrial) {
        $pinVerifier = Join-Path $RepoRoot "tools/ci/film_toolchain.py"
        & python $pinVerifier verify $FilmTrial
        if ($LASTEXITCODE -ne 0) { throw "Exact film setup tool and SDK hash verification failed." }
    }
    Write-Host "[NW-DOCTOR] all pinned toolchain requirements match exactly."
    exit 0
} catch {
    Write-Error "[NW-DOCTOR] $($_.Exception.Message)"
    exit 1
}
