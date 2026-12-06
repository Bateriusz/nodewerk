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

# The ordinary exporter writes film.nwp next to the executable in its
# .export directory. Bind the native observations to that exact package
# and to the score digest declared in the editable master.
$package = Join-Path ([IO.Path]::ChangeExtension($exe, '.export')) 'film.nwp'
$packageHash = (Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLowerInvariant()
$exeHash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
$scoreHash = 'eb53c5e16a64b9bf08d12f48e4be3738401befe8360ffdf6ea4b961ad8f693cf'
$assets = 'NW_FILM_ASSETS=verified cues:13 titles:0 score_end:2976000 presentation_end:2976000'
$identity = "NW_FILM_PACKAGE_SHA256=$packageHash NW_FILM_SCORE_SHA256=$scoreHash"
$transport = 'NW_FILM_TRANSPORT=natural segments:13 score_end:2976000 presentation_end:2976000'

foreach ($option in @('--verify-assets', '--verify-transport')) {
    $observed = @(& $exe $option)
    if ($LASTEXITCODE -ne 0) { throw "$option failed (exit $LASTEXITCODE)." }
    $observed
    $markers = @($observed | Where-Object { $_ -clike 'NW_FILM_*' })
    $expected = @($assets, $identity)
    if ($option -eq '--verify-transport') { $expected += $transport }
    if ($markers.Count -ne $expected.Count) {
        throw "$option returned an unexpected number of film verification markers."
    }
    foreach ($marker in $expected) {
        if ($markers -cnotcontains $marker) {
            throw "$option did not prove the expected package, score or transport marker: $marker"
        }
    }
}

if ((Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash.ToLowerInvariant() -cne $packageHash -or
    (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant() -cne $exeHash) {
    throw 'The verified package or executable changed during the checks.'
}
Get-FileHash -LiteralPath $exe -Algorithm SHA256
