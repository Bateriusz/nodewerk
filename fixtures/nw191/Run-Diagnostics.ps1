[CmdletBinding()]
param([switch]$Smoke, [string]$Recover, [string]$Preflight)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -lt 1 -or -not [Environment]::Is64BitProcess) {
    throw 'Windows PowerShell 5.1 x64 is required.'
}
$root = $PSScriptRoot
$python = Join-Path $root 'runtime\python.exe'
$script = Join-Path $root 'runtime\retained_pso_collect.py'
$arguments = @('-B', $script, '--bundle', $root)
if ($Smoke) { $arguments += @('--smoke', '--preflight', $Preflight) }
if ($Recover) { $arguments += @('--recover', $Recover) }
& $python @arguments
exit $LASTEXITCODE
