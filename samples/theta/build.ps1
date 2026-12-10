[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Output,
    [string]$NodewerkRoot = (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent),
    [string]$Python = 'python',
    [string]$Dxc = 'dxc.exe'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = (Resolve-Path -LiteralPath $NodewerkRoot).Path
$compiler = Join-Path $root 'tools\nodewerkc.py'
$graph = Join-Path $PSScriptRoot 'theta.nwgraph'
$verify = Join-Path $PSScriptRoot 'verify_source.py'
$dxcPath = (Get-Command $Dxc -CommandType Application -ErrorAction Stop).Source
if ([System.IO.Path]::GetExtension($Output) -ine '.exe') {
    throw 'Output must name a standalone .exe.'
}
& $Python -B $verify --nodewerk-root $root --negative-controls
if ($LASTEXITCODE -ne 0) { throw "Theta source check failed: $LASTEXITCODE" }
& $Python -B $compiler export $graph $Output --dxc $dxcPath
if ($LASTEXITCODE -ne 0) { throw "Nodewerk export failed: $LASTEXITCODE" }
