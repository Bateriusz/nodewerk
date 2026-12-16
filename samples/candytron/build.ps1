# Run in the pinned Nodewerk Windows x64 release developer environment.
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
$source = Join-Path $PSScriptRoot 'candytron.nwgraph'
$python = (Get-Command python.exe -CommandType Application -ErrorAction Stop).Source
$dxc = (Get-Command dxc.exe -CommandType Application -ErrorAction Stop).Source

if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) { throw 'Nodewerk SDK compiler not found.' }
$editable = $PSScriptRoot.TrimEnd('\')
if ($out.TrimEnd('\') -eq $editable -or
    $out.StartsWith($editable + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Keep generated products outside the editable source kit.'
}
if (-not (Test-Path -LiteralPath $out -PathType Container)) {
    New-Item -ItemType Directory -Force -Path $out | Out-Null
}
$exe = Join-Path $out 'candytron.exe'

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
    & $exe $option
    if ($LASTEXITCODE -ne 0) { throw "$option failed (exit $LASTEXITCODE)." }
}
Get-FileHash -LiteralPath $exe -Algorithm SHA256
