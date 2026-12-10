[CmdletBinding()]
param(
    [string]$Dxc = 'dxc.exe',
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
$root = if ($env:NODEWERK_SDK_ROOT) { $env:NODEWERK_SDK_ROOT } else { Join-Path $PSScriptRoot '..\..' }
$root = (Resolve-Path -LiteralPath $root).Path
$tool = Join-Path $root 'tools\nodewerkc.py'
$graph = Join-Path $PSScriptRoot 'debris-village-study.nwgraph'
if (-not (Test-Path -LiteralPath $tool -PathType Leaf)) { throw 'Set NODEWERK_SDK_ROOT to a compatible Nodewerk SDK.' }
if (-not $OutDir) { $OutDir = Join-Path $root 'out\debris-village-study' }
$null = New-Item -ItemType Directory -Force -Path $OutDir
$exe = Join-Path (Resolve-Path -LiteralPath $OutDir).Path 'debris-village-study.exe'

& python $tool validate $graph
if ($LASTEXITCODE -ne 0) { throw 'Composition validation failed.' }
& python $tool export $graph $exe --dxc $Dxc
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Ordinary Windows whole-film export failed.' }
& $exe --verify-assets
if ($LASTEXITCODE -ne 0) { throw 'Native asset verification failed.' }
& $exe --verify-transport
if ($LASTEXITCODE -ne 0) { throw 'Native transport verification failed.' }
Get-FileHash -LiteralPath $exe -Algorithm SHA256
