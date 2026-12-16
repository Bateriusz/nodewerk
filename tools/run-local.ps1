[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ExpectedIndex,
    [Parameter(Mandatory=$true)][string]$ExpectedArchive,
    [string]$AdapterIndex,
    [string]$ExpectedAdapter,
    [switch]$VerifyOnly
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$clock = [Diagnostics.Stopwatch]::StartNew()
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) { throw 'Windows PowerShell 5.1 required' }
# An inherited PowerShell 7 PSModulePath can hide the stock 5.1 cmdlets.
# Import only the built-in modules from this engine, not ambient search paths.
# This launcher runs in a dedicated PS5.1 process. Also pass the stock path
# to the collector's own Windows PowerShell CIM/telemetry subprocesses.
$env:PSModulePath = [IO.Path]::Combine($PSHOME,'Modules')
foreach ($moduleName in @('Microsoft.PowerShell.Management','Microsoft.PowerShell.Utility')) { Import-Module -Name ([IO.Path]::Combine($PSHOME,'Modules',$moduleName,($moduleName+'.psd1'))) -Scope Local -ErrorAction Stop }
$choice = $PSBoundParameters.ContainsKey('AdapterIndex')
if ($choice -ne $PSBoundParameters.ContainsKey('ExpectedAdapter') -or ($choice -and $VerifyOnly)) { throw 'Incomplete or forbidden choice' }
if ($choice -and ($AdapterIndex -cnotmatch '\A(0|[1-9][0-9]{0,9})\z' -or [uint64]$AdapterIndex -gt 4294967295 -or
    $ExpectedAdapter -cnotmatch '\A[0-9A-F]{8}:[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{8}-[0-9A-F]{8}\z')) { throw 'Invalid choice' }
if ($ExpectedArchive -cnotmatch '\A[a-f0-9]{64}\z' -or $ExpectedIndex -cnotmatch '\A[a-f0-9]{64}\z') { throw 'Invalid pins' }
$index = Join-Path $PSScriptRoot 'film-local.json'
if ((Microsoft.PowerShell.Utility\Get-FileHash -LiteralPath $index -Algorithm SHA256).Hash -ne $ExpectedIndex) { throw 'Wrong packet' }
$doc = Get-Content -LiteralPath $index -Raw -Encoding UTF8 | ConvertFrom-Json
if ($doc.schema -cne 'nodewerk.film-local.v1' -or $doc.role -cne 'offline-handoff') { throw 'Wrong version' }
$members = @{}
foreach ($row in $doc.files) {
    if ($members.ContainsKey($row.path)) { throw 'Aliased path' }
    $members.Add($row.path, $row)
}
function Check-Directory([string]$Path) {
    foreach ($item in (Get-ChildItem -LiteralPath $Path -Force)) {
        if ($clock.Elapsed.TotalSeconds -ge 120) { throw 'Verification expired' }
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected link' }
        if ($item.PSIsContainer) { Check-Directory $item.FullName; continue }
        if ($item.FullName -ceq $index) { continue }
        $relative = $item.FullName.Substring($PSScriptRoot.Length + 1).Replace('\','/')
        $row = $members[$relative]
        if (!$row -or $row.path -cne $relative -or $item.Length -ne $row.bytes -or
            (Microsoft.PowerShell.Utility\Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash -ne $row.sha256) { throw 'Unexpected or changed file' }
        $members.Remove($relative)
    }
}
Check-Directory $PSScriptRoot
if ($members.Count -ne 0) { throw 'Missing file' }
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
Remove-Item Env:PYTHONPATH,Env:PYTHONHOME,Env:GH_TOKEN,Env:GITHUB_TOKEN,Env:NODEWERK_ADAPTER_LUID -ErrorAction SilentlyContinue
$remaining = 120000 - $clock.ElapsedMilliseconds
if ($remaining -le 0) { throw 'Verification expired' }
$opts = @($ExpectedIndex,$ExpectedArchive,"$remaining")
if ($choice) { $opts += @('--choice',$AdapterIndex,$ExpectedAdapter) }
if ($VerifyOnly) { $opts += '--verify-only' }
# The original hosted invocation returned without a usable exit code,
# even though the packed interpreter is a console-subsystem executable.
# Do not read its ambient LASTEXITCODE. Wait for the actual process/tree,
# keep the original console (including live choice output), and use its exit code.
# All option values are validated pins, integers or fixed flags; only the
# absolute script filename needs quoting for Start-Process's joined argument list.
$python = Join-Path $PSScriptRoot 'python\python.exe'
$scriptPath = Join-Path $PSScriptRoot 'tools\film_local.py'
$nativeArgs = @('-I','-B',('"' + $scriptPath + '"')) + $opts
$process = Microsoft.PowerShell.Management\Start-Process -FilePath $python -ArgumentList $nativeArgs -WorkingDirectory (Get-Location).ProviderPath -NoNewWindow -Wait -PassThru
try {
    if (!$process.HasExited) { throw 'Interpreter did not retire' }
    $code = $process.ExitCode
} finally {
    $process.Dispose()
}
exit $code
