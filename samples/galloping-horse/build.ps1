# Compile the supplied graph on Windows. Do not generate any visual, musical or
# renderer logic here. This requires the ordinary generic film EXE route (NW-29).
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Output,
    [Parameter(Mandatory=$true)][string]$Dxc,
    [string]$RepoRoot,
    [string]$Python = 'python',
    [switch]$CompareDxr
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
# An extracted editable project is not necessarily inside the SDK checkout.
# Honour an explicit binding first; a configured but invalid path must fail
# rather than silently selecting another SDK/version.
if (-not $PSBoundParameters.ContainsKey('RepoRoot')) {
    $RepoRoot = [Environment]::GetEnvironmentVariable('NODEWERK_ROOT','Process')
    if ([string]::IsNullOrWhiteSpace($RepoRoot)) { $RepoRoot = Join-Path $PSScriptRoot '../..' }
}
if ([string]::IsNullOrWhiteSpace($RepoRoot)) { throw 'RepoRoot cannot be empty.' }
$root = (Resolve-Path -LiteralPath $RepoRoot).Path
$dxcPath = (Resolve-Path -LiteralPath $Dxc).Path
$dest = [IO.Path]::GetFullPath($Output)
if (Test-Path -LiteralPath $dest) { throw 'Output must be a new directory (existing editor projects are never overwritten).' }
$cli = Join-Path (Join-Path $root 'tools') 'nodewerkc.py'
if (-not (Test-Path -LiteralPath $cli -PathType Leaf)) { throw 'RepoRoot must be a Nodewerk checkout with the ordinary compiler.' }
$priorRoot = [Environment]::GetEnvironmentVariable('NODEWERK_ROOT','Process')
try {
    [Environment]::SetEnvironmentVariable('NODEWERK_ROOT',$root,'Process')
    [void][IO.Directory]::CreateDirectory($dest)
    $source = Join-Path $dest 'source'
    & $Python (Join-Path $PSScriptRoot 'sample.py') stage $source
    if ($LASTEXITCODE -ne 0) { throw 'Staging the editable project failed.' }
    & $Python (Join-Path $PSScriptRoot 'sample.py') inspect $source
    if ($LASTEXITCODE -ne 0) { throw 'Score identity, clock or locomotion verification failed.' }
    $exe = Join-Path $dest 'galloping-horse.exe'
    $exportArgs = @('export', (Join-Path $source 'galloping-horse.nwgraph'), $exe, '--dxc', $dxcPath,
                    '--report', (Join-Path $dest 'build-receipt.json'))
    if ($CompareDxr) { $exportArgs += '--film-dxr-comparison' }
    & $Python $cli @exportArgs
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        throw 'Ordinary full-film EXE export failed. Do not rename a Cube binary or substitute an unverified template.'
    }
    $package = Join-Path $dest 'galloping-horse.export\film.nwp'
    if (-not (Test-Path -LiteralPath $package -PathType Leaf)) { throw 'Missing independent film.nwp export.' }
    $packageHash = (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLowerInvariant()
    $scoreHash = 'e47a38f46f6c90cc404092eb0e7cea21aa4efa0a17c6d9a2cd156d5f9facbc99'
    $verification = @(& $exe --verify-assets)
    if ($LASTEXITCODE -ne 0) { throw 'The generic native player rejected its own assets.' }
    $lines = $verification -join "`n"
    if (-not $lines.Contains("NW_FILM_PACKAGE_SHA256=$packageHash") -or
        -not $lines.Contains("NW_FILM_SCORE_SHA256=$scoreHash")) {
        throw 'Embedded film/score digest did not match the independent NWP and accepted NW-24 score.'
    }
    $verification | Set-Content -LiteralPath (Join-Path $dest 'verify-assets.txt') -Encoding UTF8
    if ($CompareDxr) {
        # Verify the linked comparison assets separately, without asking for
        # physical hardware execution or pretending the SDK selected DXR.
        $optional = @(& $exe --verify-dxr-assets)
        if ($LASTEXITCODE -ne 0) { throw 'The generic native player rejected the optional DXR assets.' }
        $receipt = Get-Content -Raw -LiteralPath (Join-Path $dest 'build-receipt.json') | ConvertFrom-Json
        $side = $receipt.dxr_comparison
        if ($side.common_sha256 -cne $packageHash -or $side.score_sha256 -cne $scoreHash -or
            $side.default_backend -cne 'common' -or $side.cues.Count -ne 4 -or $side.shader_slots.Count -ne 4) {
            throw 'DXR comparison does not match the ordinary four-act film.'
        }
        $marker = "NW23_DXR_ASSETS=verified hardware:not_run package_sha256:$packageHash sidecar_sha256:$($side.sidecar_sha256) cues:4 shaders:4"
        if ($optional -cnotcontains $marker) { throw 'The independent native DXR verification did not match the export receipt.' }
        $optional | Set-Content -LiteralPath (Join-Path $dest 'verify-dxr-assets.txt') -Encoding UTF8
    }
    $entry = Get-Item -LiteralPath $exe
    $digest = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    Write-Output ("Windows standalone: {0} ({1} bytes, SHA-256 {2})" -f $entry.FullName,$entry.Length,$digest)
} finally {
    [Environment]::SetEnvironmentVariable('NODEWERK_ROOT',$priorRoot,'Process')
}
