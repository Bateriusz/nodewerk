[CmdletBinding()]
param([string]$Dxc = 'dxc.exe', [string]$OutDir = (Join-Path $PSScriptRoot 'build'), [switch]$PrepareOnly, [switch]$CompareDxr)
$ErrorActionPreference = 'Stop'
$root = if ($env:NODEWERK_SDK_ROOT) { $env:NODEWERK_SDK_ROOT } else { Join-Path $PSScriptRoot '..\..' }
$tool = Join-Path $root 'tools\nodewerkc.py'
$helper = Join-Path $PSScriptRoot 'project.py'
& python $helper prepare $PSScriptRoot
if ($LASTEXITCODE -ne 0) { throw 'Failed to prepare exact NW-26 editable inputs.' }
if ($PrepareOnly) { return }
$graph = Join-Path $PSScriptRoot 'in-walks-barbarella.nwgraph'
& python $helper check $graph
if ($LASTEXITCODE -ne 0) { throw 'Source closure, clock or continuity checks failed.' }
& python $tool validate $graph
if ($LASTEXITCODE -ne 0) { throw 'Composition validation failed.' }
$null = New-Item -ItemType Directory -Force -Path $OutDir
$name = if ($CompareDxr) { 'in-walks-barbarella-compare.exe' } else { 'in-walks-barbarella.exe' }
$exe = Join-Path $OutDir $name
$extra = @()
if ($CompareDxr) { $extra += '--film-dxr-comparison' }
& python $tool export $graph $exe --dxc $Dxc @extra
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Generic Windows whole-film EXE export failed.' }
Get-FileHash -LiteralPath $exe -Algorithm SHA256
