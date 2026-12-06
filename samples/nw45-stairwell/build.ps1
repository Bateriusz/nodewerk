# Run inside the Nodewerk pinned Windows x64 release developer environment.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$SdkRoot,
    [Parameter(Mandatory = $true)][string]$OutputDirectory
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $SdkRoot).Path
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$compiler = Join-Path $root 'tools\nodewerkc.py'
$source = Join-Path $PSScriptRoot 'nw45-stairwell.nwgraph'
$python = (Get-Command python.exe -CommandType Application).Source
$dxc = (Get-Command dxc.exe -CommandType Application).Source

if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) { throw 'Nodewerk SDK compiler not found.' }
if ($out.TrimEnd('\') -eq $PSScriptRoot.TrimEnd('\') -or
    $out.StartsWith($PSScriptRoot.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Keep generated products outside the editable source kit.'
}
if (-not (Test-Path -LiteralPath $out -PathType Container)) {
    New-Item -ItemType Directory -Force -Path $out | Out-Null
}
$exe = Join-Path $out 'nw45-stairwell.exe'

Push-Location -LiteralPath $root
try {
    & $python -B $compiler validate $source
    if ($LASTEXITCODE -ne 0) { throw "Validation failed (exit $LASTEXITCODE)." }
    & $python -B $compiler export $source $exe --dxc $dxc
    if ($LASTEXITCODE -ne 0) { throw "Whole-film export failed (exit $LASTEXITCODE)." }
} finally {
    Pop-Location
}

foreach ($option in @('--verify-assets', '--verify-transport')) {
    $observed = @(& $exe $option)
    if ($LASTEXITCODE -ne 0) { throw "$option failed (exit $LASTEXITCODE)." }
    $observed
    if ($observed -notcontains 'NW_FILM_ASSETS=verified cues:10 titles:0 score_end:2256000 presentation_end:2256000') {
        throw "$option did not prove the expected asset identity and endpoint."
    }
    if ($option -eq '--verify-transport' -and
        $observed -notcontains 'NW_FILM_TRANSPORT=natural segments:10 score_end:2256000 presentation_end:2256000') {
        throw "$option did not reach natural completion on the controlled sample clock."
    }
}
Get-FileHash -LiteralPath $exe -Algorithm SHA256
