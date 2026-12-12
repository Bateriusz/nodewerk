# Reproduce root selection from both SDK and extracted source layouts.
# The compiler is a fixture that intentionally refuses to produce an EXE.
[CmdletBinding()]
param(
    [string]$Python = 'python',
    [string]$BuildScript = (Join-Path $PSScriptRoot 'build.ps1')
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$temp = Join-Path ([IO.Path]::GetTempPath()) ('nodewerk build roots ' + [Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($temp)
$original = [Environment]::GetEnvironmentVariable('NODEWERK_ROOT','Process')
$dxc = Join-Path $temp 'unused-dxc'
[IO.File]::WriteAllText($dxc,'not executed')
$stub = @'
import json
import os
from pathlib import Path
import sys

assert sys.argv[1] == "export", sys.argv
assert Path(sys.argv[2]).name == "galloping-horse.nwgraph", sys.argv
assert Path(sys.argv[2]).is_file(), sys.argv
payload = {"compiler": str(Path(__file__).resolve().parents[1]),
           "root": os.environ["NODEWERK_ROOT"], "dxr": sys.argv.count("--film-dxr-comparison")}
(Path(sys.argv[3]).parent / "invoked.json").write_text(json.dumps(payload), encoding="utf-8")
sys.exit(73)
'@
$fixture = @'
from pathlib import Path
import sys

action, folder = sys.argv[1:]
graph = Path(folder) / "galloping-horse.nwgraph"
if action == "stage":
    graph.parent.mkdir()
    graph.write_text("test-only graph; not used by a real compiler", encoding="utf-8")
else:
    assert action == "inspect" and graph.is_file(), sys.argv
'@

function New-Directory([string]$name) {
    $out = Join-Path $temp $name
    [void][IO.Directory]::CreateDirectory($out)
    return $out
}

function New-CompilerFixture([string]$root) {
    $tools = Join-Path $root 'tools'
    [void][IO.Directory]::CreateDirectory($tools)
    [IO.File]::WriteAllText((Join-Path $tools 'nodewerkc.py'),$stub)
}

function New-ProjectFixture([string]$project) {
    [void][IO.Directory]::CreateDirectory($project)
    Copy-Item -LiteralPath $BuildScript -Destination (Join-Path $project 'build.ps1')
    [IO.File]::WriteAllText((Join-Path $project 'sample.py'),$fixture)
}

function Test-Selection([string]$case,[string]$project,[string]$environment,[string]$expected,[switch]$Explicit,[switch]$CompareDxr) {
    [Environment]::SetEnvironmentVariable('NODEWERK_ROOT',$environment,'Process')
    $output = Join-Path $temp $case
    $callArgs = @{Output=$output;Dxc=$dxc;Python=$Python}
    if ($CompareDxr) { $callArgs['CompareDxr']=$true }
    if ($Explicit) { $callArgs['RepoRoot']=$expected }
    try {
        $script = Join-Path $project 'build.ps1'
        & $script @callArgs
        throw 'Expected the test compiler to reject the export.'
    } catch {
        if ($_.Exception.Message -notlike 'Ordinary full-film EXE export failed.*') { throw }
    }
    $json = Get-Content -LiteralPath (Join-Path $output 'invoked.json') -Raw | ConvertFrom-Json
    if ($json.compiler -cne $expected -or $json.root -cne $expected) {
        throw "$case chose an unexpected checkout for the compiler or graph staging."
    }
    if ([int]$json.dxr -ne [int]$CompareDxr.IsPresent) { throw "$case forwarded an incorrect DXR request." }
    $current = [Environment]::GetEnvironmentVariable('NODEWERK_ROOT','Process')
    if ([string]$current -cne [string]$environment) { throw "$case did not restore the process environment." }
    Write-Output "PASS $case"
}

try {
    $sdk = New-Directory 'source SDK'
    $other = New-Directory 'override SDK'
    $external = New-Directory 'extracted editable folder'
    $inTree = Join-Path (Join-Path $sdk 'samples') 'galloping-horse'
    New-CompilerFixture $sdk
    New-CompilerFixture $other
    New-ProjectFixture $external
    New-ProjectFixture $inTree
    Test-Selection 'extracted-environment-default' $external $sdk $sdk
    Test-Selection 'extracted-explicit-override' $external $other $sdk -Explicit
    Test-Selection 'checkout-relative-default' $inTree '' $sdk
    Test-Selection 'extracted-explicit-dxr' $external $sdk $sdk -CompareDxr
} finally {
    [Environment]::SetEnvironmentVariable('NODEWERK_ROOT',$original,'Process')
    [IO.Directory]::Delete($temp,$true)
}
