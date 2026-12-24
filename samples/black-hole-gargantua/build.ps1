[CmdletBinding()]
param(
    [string]$Dxc = 'dxc.exe',
    [string]$OutDir = (Join-Path $PSScriptRoot 'build'),
    [switch]$PrepareOnly,
    [switch]$VerifyReference
)
$ErrorActionPreference = 'Stop'
# Studio and the compiler secure links by restricting them to real sibling files.
# In prepare-only mode stage the score next to the repository's editable graph.
$graphName = 'black-hole-gargantua.nwgraph'
$repo = if ($env:NODEWERK_SDK_ROOT) {
    (Resolve-Path -LiteralPath $env:NODEWERK_SDK_ROOT).Path
} else {
    (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
}
$tool = Join-Path $repo 'tools\nodewerkc.py'
& python (Join-Path $PSScriptRoot 'project.py') prepare $PSScriptRoot
if ($LASTEXITCODE -ne 0) { throw 'Unable to stage the editable source closure.' }
if ($PrepareOnly) { return }
$out = [IO.Path]::GetFullPath($OutDir)
$null = New-Item -ItemType Directory -Force -Path $out
$graph = Join-Path $PSScriptRoot $graphName
if ($VerifyReference) {
    & python (Join-Path $PSScriptRoot 'project.py') check $graph
    if ($LASTEXITCODE -ne 0) { throw 'Reference visual clock, score or orbit checks failed.' }
}
& python $tool validate $graph
if ($LASTEXITCODE -ne 0) { throw 'Nodewerk rejected the production.' }
$exe = Join-Path $out 'black-hole-gargantua.exe'
# One ordinary export. Do not fork a runtime, rewrite the graph, build per cut,
# convert an audition to a soundtrack, or substitute a dummy player template.
& python $tool export $graph $exe --dxc $Dxc
if ($LASTEXITCODE -ne 0) { throw 'Standalone export failed. A nodewerkc release with generic whole-film EXE support is required.' }
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Compiler reported success without an executable.' }
(Get-FileHash -LiteralPath $exe -Algorithm SHA256) | Format-List Hash,Path
