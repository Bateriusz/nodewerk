param(
    [Parameter(Mandatory=$true)][string]$Sdk,
    [string]$Output = (Join-Path $PSScriptRoot 'out/candytron-opening.exe')
)
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $Sdk 'tools/nodewerkc.py'
$dxc = (Get-Command dxc.exe -ErrorAction Stop).Source
& python $compiler export (Join-Path $PSScriptRoot 'candytron-opening.nwgraph') $Output --dxc $dxc
if ($LASTEXITCODE -ne 0) { throw "Ordinary Candytron opening export failed ($LASTEXITCODE)." }
