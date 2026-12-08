[CmdletBinding()]
param(
    [switch]$SelfTest,
    [string]$Python = 'python.exe',
    [string]$Receipt = (Join-Path $PWD 'nw144-rtx-receipt.json')
)

$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) {
    throw 'Windows PowerShell 5.1 is required.'
}

$PythonExe = (Get-Command $Python -CommandType Application -ErrorAction Stop).Source
if ($SelfTest) {
    & $PythonExe -I -B -c "import runpy,sys; p=sys.argv.pop(1); sys.path.insert(0,p); runpy.run_path(p+'/test_nw144_rtx_launcher.py',run_name='__main__')" $PSScriptRoot
} else {
    $Bundle = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
    & $PythonExe -I -B -c "import runpy,sys; p=sys.argv.pop(1); sys.path.insert(0,p); runpy.run_path(p+'/nw144_rtx.py',run_name='__main__')" $PSScriptRoot --bundle $Bundle --receipt $Receipt
}
exit $LASTEXITCODE
