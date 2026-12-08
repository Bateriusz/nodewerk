param([ValidateRange(2,6)][int]$Repeats=3,[string]$Adapter="")
$ErrorActionPreference='Stop'
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) { throw 'Use Windows PowerShell 5.1' }
Set-Location -LiteralPath $PSScriptRoot
$arguments=@('-3','-I','-B', (Join-Path $PSScriptRoot 'collect.py'), '--repeats', "$Repeats")
if($Adapter){$arguments+=@('--adapter',$Adapter)}
& py @arguments
exit $LASTEXITCODE
