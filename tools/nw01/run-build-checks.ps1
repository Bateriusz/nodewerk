#!/usr/bin/env pwsh
[CmdletBinding()]
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path,
    [string]$SummaryPath = "",
    [switch]$HostedEvidence
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if (-not $IsWindows) {
    Write-Error "NW-01 BuildChecks require Windows."
    exit 1
}

Import-Module (Join-Path $PSScriptRoot "Nw01.Windows.psm1") -Force
try {
    Enter-NwBuildEnvironment -RepoRoot $RepoRoot | Out-Null
    if ($HostedEvidence) {
        if ($SummaryPath -or -not $env:RUNNER_TEMP -or -not $env:GITHUB_OUTPUT) {
            throw "Hosted BuildChecks requires the protected runner output and its own summary path."
        }
        $python = Get-Command python -ErrorAction Stop
        $issuer = Join-Path $RepoRoot "tools/ci/nw01_build_checks_evidence.py"
        $sealed = & $python.Source -E -s -B $issuer run --repo-root $RepoRoot --temp-root $env:RUNNER_TEMP --authority current-source-v1
        if ($LASTEXITCODE -ne 0) { throw "Could not verify and seal hosted BuildChecks observations." }
        $publication = $sealed | ConvertFrom-Json
        if ($publication.publication_archive -match '[\r\n*?\[\]]' -or
            (Split-Path -Leaf $publication.publication_archive) -cne 'nw01-build-checks.zip' -or
            -not (Test-Path -LiteralPath $publication.publication_archive -PathType Leaf) -or
            $publication.receipt_sha256 -cnotmatch '^[0-9a-f]{64}$' -or
            $publication.inner_sha256 -cnotmatch '^[0-9a-f]{64}$') {
            throw "Invalid hosted BuildChecks publication identity."
        }
        @(
            "publication_archive=$($publication.publication_archive)",
            "missing_policy=error",
            "receipt_sha256=$($publication.receipt_sha256)",
            "inner_sha256=$($publication.inner_sha256)"
        ) | Out-File -LiteralPath $env:GITHUB_OUTPUT -Encoding utf8 -Append
        Write-Host "[NW-BUILDCHECKS] PASS receipt=$($publication.receipt_sha256)"
        exit 0
    }
    if ([string]::IsNullOrWhiteSpace($SummaryPath)) {
        $base = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { Join-Path (Split-Path -Parent $RepoRoot) "nodewerk-evidence" }
        New-Item -ItemType Directory -Force -Path $base | Out-Null
        $SummaryPath = Join-Path $base "nw01-build-checks.json"
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $SummaryPath) | Out-Null
    }

    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) { $python = Get-Command python3 -ErrorAction SilentlyContinue }
    if (-not $python) { throw "Python 3 was not found in PATH." }

    & $python.Source (Join-Path $RepoRoot "tools\verify_nw01.py") --mode BuildChecks --summary-json $SummaryPath
    $code = $LASTEXITCODE
    if (-not (Test-Path $SummaryPath -PathType Leaf)) {
        throw "BuildChecks did not produce summary JSON (exit code $code)."
    }
    $summary = Get-Content -Raw $SummaryPath | ConvertFrom-Json
    if ($code -ne 0 -or $summary.build_checks_passed -ne $true) {
        throw "BuildChecks failed (exit code $code, concrete_failures=$($summary.concrete_failures -join ','), missing=$($summary.missing_required_checks -join ','))."
    }
    foreach ($name in @("reproducibility_build", "msvc_ltcg_build", "clang_debug_symbols", "msvc_debug_symbols", "failure_recovery")) {
        if ($summary.checks.$name.passed -ne $true) { throw "Required concrete check '$name' did not pass." }
    }
    Write-Host "[NW-BUILDCHECKS] PASS summary=$SummaryPath"
    exit 0
} catch {
    Write-Error "[NW-BUILDCHECKS] $($_.Exception.Message)"
    exit 1
}
