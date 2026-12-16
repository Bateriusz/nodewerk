[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ExpectedIndex,
    [Parameter(Mandatory=$true)][string]$ExpectedArchive,
    [string]$AdapterIndex,
    [string]$ExpectedAdapter,
    [switch]$VerifyOnly,
    [switch]$RequireCandidateStartup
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
if ($RequireCandidateStartup -and !$VerifyOnly) { throw 'Candidate startup proof requires VerifyOnly' }
function Read-CandidateBytes([string]$Path, [int]$Limit) {
    $stream = [IO.File]::OpenRead($Path)
    try {
        $length = $stream.Length
        if ($length -lt 1 -or $length -gt $Limit -or $clock.Elapsed.TotalSeconds -ge 120) { throw 'Candidate startup read exceeds bound' }
        $reader = [IO.BinaryReader]::new($stream)
        try {
            $bytes = $reader.ReadBytes([int]$length + 1)
            if ($bytes.Length -ne $length -or $clock.Elapsed.TotalSeconds -ge 120) { throw 'Candidate startup file changed' }
            return ,$bytes
        } finally { $reader.Dispose() }
    } finally { $stream.Dispose() }
}
$index = Join-Path $PSScriptRoot 'film-local.json'
if ($RequireCandidateStartup -and ((Get-Item -LiteralPath $index).Length -gt 16777216)) { throw 'Oversize candidate index' }
if ((Microsoft.PowerShell.Utility\Get-FileHash -LiteralPath $index -Algorithm SHA256).Hash -ne $ExpectedIndex) { throw 'Wrong packet' }
$doc = Get-Content -LiteralPath $index -Raw -Encoding UTF8 | ConvertFrom-Json
if ($doc.schema -cne 'nodewerk.film-local.v1' -or $doc.role -cne 'offline-handoff') { throw 'Wrong version' }
$extra = 'tools/nw06_retained_procedural_tables.py'
$policy = 'python/python312._pth'
$hasExtra = @($doc.files | Where-Object { $_.path -ieq $extra }).Count -ne 0
$hasReservedPolicy = @($doc.files | Where-Object { $_.path -ieq $policy }).Count -ne 0
# These signals can only demand stricter validation; neither authenticates
# a run or permits the production candidate exporter.
$hasCampaign = $doc.PSObject.Properties['production'] -and $doc.production -and
    $doc.production.PSObject.Properties['pr'] -and $doc.production.PSObject.Properties['source_ref'] -and
    $doc.production.pr -is [string] -and $doc.production.pr -ceq '299' -and
    $doc.production.source_ref -ceq 'refs/heads/dot/nw295-rdl12-typed-geometry-tables'
$candidateRequired = $RequireCandidateStartup -or $hasExtra -or $hasReservedPolicy -or $hasCampaign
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
        if ($candidateRequired) {
            if (($relative -ieq $extra -and ($item.Length -lt 1 -or $item.Length -gt 65536)) -or
                ($relative -ieq 'provenance/build.json' -and ($item.Length -lt 1 -or $item.Length -gt 1048576)) -or
                ($relative -ieq $policy -and ($relative -cne $policy -or $item.Length -ne 11))) {
                throw 'Candidate startup member exceeds bound'
            }
        }
        if (!$row -or $row.path -cne $relative -or $item.Length -ne $row.bytes -or
            (Microsoft.PowerShell.Utility\Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash -ne $row.sha256) { throw 'Unexpected or changed file' }
        $members.Remove($relative)
    }
}
Check-Directory $PSScriptRoot
if ($members.Count -ne 0) { throw 'Missing file' }
$candidateStartup = $false
$factsPath = Join-Path $PSScriptRoot 'provenance/build.json'
# Stock packets already require this small generated record. The marker must
# not silently downgrade if the candidate decoder is missing from inventory.
$raw = Read-CandidateBytes $factsPath 1048576
$digestTool = [Security.Cryptography.SHA256]::Create()
try { $factsHash = [BitConverter]::ToString($digestTool.ComputeHash($raw)).Replace('-','').ToLowerInvariant() }
finally { $digestTool.Dispose() }
if ($factsHash -cne $doc.build) { throw 'Wrong build provenance' }
$facts = [Text.UTF8Encoding]::new($false,$true).GetString($raw) | ConvertFrom-Json
$hasCandidateFact = $null -ne $facts.PSObject.Properties['candidate_startup']
if ($candidateRequired -or $hasCandidateFact) {
    if ((Get-Item -LiteralPath $index).Length -gt 16777216) { throw 'Oversize candidate index' }
    if (!$hasExtra -or !$hasCandidateFact) { throw 'Missing candidate startup policy/helper' }
    $startup = $facts.candidate_startup
    if ($startup.runtime.role -cne 'film-local-rgt1-startup.v1' -or
        ($startup.runtime.paths -join '|') -cne 'Lib|DLLs' -or
        $startup.decoder.path -cne $extra -or $startup.decoder.bytes -lt 1 -or $startup.decoder.bytes -gt 65536) {
        throw 'Foreign candidate startup closure'
    }
    $havePolicy = $false
    $startupRequired = @('python.exe','python312.dll','Lib/os.py','Lib/encodings/__init__.py','Lib/json/__init__.py')
    $startupSeen = @{}
    $haveDllRoot = $false
    foreach ($row in $doc.files) {
        if ($clock.Elapsed.TotalSeconds -ge 120) { throw 'Verification expired' }
        $name = [string]$row.path
        if ($name -ieq $extra -and ($name -cne $extra -or $row.bytes -ne $startup.decoder.bytes -or
            $row.sha256 -cne $startup.decoder.sha256)) { throw 'Candidate decoder manifest differs' }
        if ($name -ieq 'pyvenv.cfg') { throw 'Unexpected candidate virtual environment' }
        if (!$name.StartsWith('python/',[StringComparison]::OrdinalIgnoreCase)) { continue }
        $relative = $name.Substring(7)
        if ($relative.StartsWith('DLLs/',[StringComparison]::Ordinal)) { $haveDllRoot = $true }
        if ($name -ceq $policy) {
            if ($havePolicy -or $row.bytes -ne 11 -or $row.sha256 -cne $startup.runtime.policy_sha256) {
                throw 'Foreign candidate startup file'
            }
            $havePolicy = $true
            continue
        }
        if ($relative -imatch '(^|/)(site-packages|sitecustomize|usercustomize)([./]|$)|(^|/)pyvenv\.cfg$|\.(_pth|pth|pyc|pyo|zip)$') {
            throw 'Unexpected candidate startup file'
        }
        if ($startupRequired -ccontains $relative) {
            $expected = $startup.runtime.startup.PSObject.Properties[$relative]
            if (!$expected -or $expected.Value -cne $row.sha256) { throw 'Wrong candidate CPython file identity' }
            $startupSeen.Add($relative,$true)
        }
    }
    if (!$havePolicy -or !$haveDllRoot -or $startupSeen.Count -ne $startupRequired.Count) { throw 'Incomplete candidate CPython startup files' }
    $pathBytes = Read-CandidateBytes (Join-Path $PSScriptRoot $policy) 11
    if ([Convert]::ToBase64String($pathBytes) -cne 'TGliDQpETExzDQo=') { throw 'Unapproved candidate Python path or site' }
    $candidateStartup = $true
}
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
$nativeArgs = @('-I','-B')
if ($candidateStartup) { $nativeArgs += '-S' }
$nativeArgs += @(('"' + $scriptPath + '"')) + $opts
$process = Microsoft.PowerShell.Management\Start-Process -FilePath $python -ArgumentList $nativeArgs -WorkingDirectory (Get-Location).ProviderPath -NoNewWindow -Wait -PassThru
try {
    if (!$process.HasExited) { throw 'Interpreter did not retire' }
    $code = $process.ExitCode
} finally {
    $process.Dispose()
}
exit $code
