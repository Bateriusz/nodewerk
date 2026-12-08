#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$ZipPath = '',
    [string]$DxcArchive = '',
    [string]$PythonExe = '',
    [string]$ResumeWorkspace = '',
    [string]$ReplayZip = ''
)

$ErrorActionPreference = 'Stop'
$Head = '8c23abf7d12f873b665cdf6a4e2ad3f12429bdf1'
$BundleHash = '17bad6103f27f9f65bd3fb62c5c2d85be02e1cfa09bfa5e92176d4fd34e366ef'
# Exact upstream distribution pin: tools/nw01/toolchain-sources.json at $Head.
$DxcUrl = 'https://github.com/microsoft/DirectXShaderCompiler/releases/download/v1.8.2407/dxc_2024_07_31.zip'
$DxcArchiveHash = 'e2627f004f0f9424d8c71ea1314d04f38c5a5096884ae9217f1f18bd320267b5'
$Graph = 'fixtures/release-samples/joint-material-layers/stock.nwgraph'
$GraphBlob = '262107d6eca521bb5135b557e283c9f73d82f55b'
# Results always belong next to this invoked script, not the current directory
# or TEMP. A new run ID preserves all previous evidence. TEMP is for the
# transient checkout/compiler/bundle only.
$ScriptDir = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($ScriptDir)) {
    $ScriptFile = $MyInvocation.MyCommand.Path
    if ([string]::IsNullOrWhiteSpace($ScriptFile)) { throw 'Cannot locate the invoked script.' }
    $ScriptDir = Split-Path -LiteralPath $ScriptFile
}
$ScriptDir = (Resolve-Path -LiteralPath $ScriptDir).ProviderPath
$RunId = [guid]::NewGuid().ToString('N').Substring(0,12)
$Root = Join-Path ([System.IO.Path]::GetTempPath()) ('nw144-' + $RunId)
$Evidence = Join-Path $ScriptDir ('NW144-evidence-' + $RunId)
$Results = Join-Path $Evidence 'stock'
$ResultZip = Join-Path $ScriptDir ('NW144-results-' + $RunId + '.zip')
$ExitCode = 1
$Outcome = 'BLOCKED'
$Stage = 'initialization'
$Completed = $false

function Assert-Hash([string]$Path, [string]$Expected) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "File not found: $Path" }
    $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -cne $Expected) { throw "SHA-256 mismatch: $Path (observed $actual)" }
}

# Native child stderr is not a PowerShell error. Use independent asynchronous
# readers to avoid pipe deadlock and take the exit status from the actual child.
# Windows CreateProcess takes a command line; quote all argv entries according
# to the usual Windows CRT backslash/double-quote rules.
function Quote-NativeArgument([string]$Value) {
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

function Invoke-NativeCapture {
    param([string]$Exe, [string[]]$Arguments)
    $start = New-Object System.Diagnostics.ProcessStartInfo
    $start.FileName = $Exe
    $start.Arguments = (($Arguments | ForEach-Object { Quote-NativeArgument $_ }) -join ' ')
    $start.WorkingDirectory = (Get-Location).ProviderPath
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $start
    try {
        if (-not $process.Start()) { throw "Could not start: $Exe" }
        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        $stdoutAwaiter = $stdoutTask.GetAwaiter()
        $stderrAwaiter = $stderrTask.GetAwaiter()
        $stdout = $stdoutAwaiter.GetResult()
        $stderr = $stderrAwaiter.GetResult()
        return [pscustomobject]@{ ExitCode = $process.ExitCode; Stdout = $stdout; Stderr = $stderr }
    } finally { $process.Dispose() }
}

function Invoke-Logged {
    param([string]$Exe, [string[]]$Arguments, [string]$Log)
    $result = Invoke-NativeCapture -Exe $Exe -Arguments $Arguments
    $utf8 = [System.Text.UTF8Encoding]::new($false)
    [System.IO.File]::WriteAllText($Log, ("[stdout]`r`n" + $result.Stdout + "`r`n[stderr]`r`n" + $result.Stderr + "`r`n[exit] " + $result.ExitCode + "`r`n"), $utf8)
    if ($result.Stdout) { Write-Host ($result.Stdout.TrimEnd()) }
    if ($result.Stderr) { Write-Host ($result.Stderr.TrimEnd()) }
    return [int]$result.ExitCode
}

function Get-NativeText {
    param([string]$Exe, [string[]]$Arguments, [string]$Log)
    $result = Invoke-NativeCapture -Exe $Exe -Arguments $Arguments
    $utf8 = [System.Text.UTF8Encoding]::new($false)
    [System.IO.File]::WriteAllText($Log, ("[stdout]`r`n" + $result.Stdout + "`r`n[stderr]`r`n" + $result.Stderr + "`r`n[exit] " + $result.ExitCode + "`r`n"), $utf8)
    if ($result.ExitCode -ne 0) { throw "Command failed (exit $($result.ExitCode)). See $Log" }
    return $result.Stdout.Trim()
}

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments, [string]$Log)
    $code = Invoke-Logged -Exe $Exe -Arguments $Arguments -Log $Log
    if ($code -ne 0) { throw "Command failed (exit $code). See $Log" }
}

New-Item -ItemType Directory -Path $Evidence -ErrorAction Stop | Out-Null
New-Item -ItemType Directory -Path $Root -ErrorAction Stop | Out-Null
Write-Host "NW144 local stock calibration; workspace: $Root"
Write-Host "Results directory: $ScriptDir"
try {
    $Stage = 'bundle identity'
    if ([string]::IsNullOrWhiteSpace($ZipPath)) {
        $ZipPath = Join-Path $ScriptDir 'NW144_DXIL_slice_spike_v2.zip'
    }
    $ZipPath = (Resolve-Path -LiteralPath $ZipPath).ProviderPath
    Assert-Hash $ZipPath $BundleHash
    $Unpacked = Join-Path $Root 'bundle'
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $Unpacked
    $Spike = Join-Path $Unpacked 'nw144_slice_spike'
    $Driver = Join-Path $Spike 'nw144_slice_spike.py'
    if (-not (Test-Path -LiteralPath $Driver -PathType Leaf)) { throw 'Prototype driver is missing.' }

    $Stage = 'local prerequisites'
    $Git = (Get-Command git.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    $PyPrefix = @()
    if ($PythonExe) {
        $Py = (Get-Command $PythonExe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    } else {
        $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($launcher) {
            $discovery = Invoke-NativeCapture -Exe $launcher.Source -Arguments @('-0p')
            $installed = $discovery.Stdout + $discovery.Stderr
            if ($installed -match '3\.12(?:\D|$)') { $Py = $launcher.Source; $PyPrefix = @('-3.12') }
            elseif ($installed -match '3\.13(?:\D|$)') { $Py = $launcher.Source; $PyPrefix = @('-3.13') }
            else { $Py = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source }
        } else { $Py = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source }
    }
    Invoke-Checked -Exe $Py -Arguments ($PyPrefix + @('-B','-c','import sys; print(sys.version); sys.exit(0 if sys.version_info[:2] in ((3,12),(3,13)) else 1)')) -Log (Join-Path $Evidence 'python-version.log')
    Invoke-Checked -Exe $Git -Arguments @('--version') -Log (Join-Path $Evidence 'git-version.log')

    $Stage = 'synthetic comparator controls'
    Push-Location -LiteralPath $Spike
    try {
        Invoke-Checked -Exe $Py -Arguments ($PyPrefix + @('-B','-m','unittest','-v','test_nw144_slice_spike.py')) -Log (Join-Path $Evidence 'unit-tests.log')
    } finally { Pop-Location }

    if ($ReplayZip) {
        $Stage = 'retained stock evidence replay (no download or compile)'
        $InputArchive = (Resolve-Path -LiteralPath $ReplayZip).ProviderPath
        $ReplayDriver = Join-Path $Spike 'replay_nw144.py'
        $ReplayReceipt = Join-Path $Evidence 'replay.json'
        $ExitCode = Invoke-Logged -Exe $Py -Arguments ($PyPrefix + @('-B',$ReplayDriver,$InputArchive,'--out',$ReplayReceipt)) -Log (Join-Path $Evidence 'replay.log')
        if (Test-Path -LiteralPath $ReplayReceipt -PathType Leaf) {
            $receiptData = Get-Content -LiteralPath $ReplayReceipt -Raw | ConvertFrom-Json
            if ($ExitCode -eq 0 -and $receiptData.outcome -ceq 'STOCK_CALIBRATION_REPLAY_ONLY') {
                $Outcome = 'STOCK_CALIBRATION_REPLAY_ONLY'
            } else { $ExitCode = 2 }
        } else { $ExitCode = 2 }
        $Completed = $true
    } else {
    $Stage = 'exact source checkout'
    $Previous = ''
    if ($ResumeWorkspace) {
        $Previous = (Resolve-Path -LiteralPath $ResumeWorkspace).ProviderPath
        $Repo = Join-Path $Previous 'repo'
        if (-not (Test-Path -LiteralPath (Join-Path $Repo '.git') -PathType Container)) { throw 'Resume workspace does not contain the previous Git checkout.' }
        Write-Host 'Reusing previous checkout; original evidence is retained.'
    } else {
        $Repo = Join-Path $Root 'repo'
        Invoke-Checked -Exe $Git -Arguments @('init','--quiet',$Repo) -Log (Join-Path $Evidence 'git-init.log')
        Invoke-Checked -Exe $Git -Arguments @('-C',$Repo,'config','core.autocrlf','false') -Log (Join-Path $Evidence 'git-autocrlf.log')
        Invoke-Checked -Exe $Git -Arguments @('-C',$Repo,'config','core.eol','lf') -Log (Join-Path $Evidence 'git-eol.log')
        Invoke-Checked -Exe $Git -Arguments @('-C',$Repo,'config','core.longpaths','true') -Log (Join-Path $Evidence 'git-longpaths.log')
        Invoke-Checked -Exe $Git -Arguments @('-C',$Repo,'remote','add','origin','https://github.com/Bateriusz/nodewerk.git') -Log (Join-Path $Evidence 'git-remote.log')
        Invoke-Checked -Exe $Git -Arguments @('-C',$Repo,'fetch','--no-tags','--depth=1','origin',$Head) -Log (Join-Path $Evidence 'git-fetch.log')
        Invoke-Checked -Exe $Git -Arguments @('-C',$Repo,'checkout','--detach',$Head) -Log (Join-Path $Evidence 'git-checkout.log')
    }
    $actualHead = Get-NativeText -Exe $Git -Arguments @('-C',$Repo,'rev-parse','HEAD') -Log (Join-Path $Evidence 'git-head.log')
    if ($actualHead -cne $Head) { throw 'Wrong checkout revision.' }
    $status = Get-NativeText -Exe $Git -Arguments @('-C',$Repo,'status','--porcelain','--untracked-files=all') -Log (Join-Path $Evidence 'git-status.log')
    if ($status) { throw 'Checkout is not clean.' }
    $blob = Get-NativeText -Exe $Git -Arguments @('-C',$Repo,'rev-parse',"${Head}:$Graph") -Log (Join-Path $Evidence 'git-graph-blob.log')
    if ($blob -cne $GraphBlob) { throw 'Wrong fixture Git blob.' }
    $GraphHash = (Get-FileHash -LiteralPath (Join-Path $Repo $Graph) -Algorithm SHA256).Hash.ToLowerInvariant()

    $Stage = 'pinned DXC download and authentication'
    # Check the repository pin again, rather than accepting a locally chosen compiler hash.
    $sources = Get-Content -LiteralPath (Join-Path $Repo 'tools/nw01/toolchain-sources.json') -Raw | ConvertFrom-Json
    $manifest = Get-Content -LiteralPath (Join-Path $Repo 'benchmarks/toolchain-manifest.v1.json') -Raw | ConvertFrom-Json
    if ($manifest.pinned_dependencies.dxc_version -cne '1.8.2407' -or
        $sources.dxc.sha256 -cne $DxcArchiveHash -or
        $sources.dxc.url_template.Replace('{version}','1.8.2407') -cne $DxcUrl) {
        throw 'Unexpected DXC source/version pin in exact checkout.'
    }
    $DxcZip = ''
    if ($DxcArchive) {
        $DxcZip = (Resolve-Path -LiteralPath $DxcArchive).ProviderPath
        Write-Host 'Using explicitly supplied DXC archive (hash verification required).'
    } elseif ($Previous) {
        $previousZip = Join-Path $Previous 'dxc_2024_07_31.zip'
        if (Test-Path -LiteralPath $previousZip -PathType Leaf) {
            $previousHash = (Get-FileHash -LiteralPath $previousZip -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($previousHash -ceq $DxcArchiveHash) {
                $DxcZip = $previousZip
                Write-Host 'Reusing authenticated DXC archive from previous workspace.'
            } else { Write-Host 'Previous download is incomplete or does not match the pin; it is retained untouched.' }
        }
    }
    if (-not $DxcZip) {
        $DxcZip = Join-Path $Root 'dxc_2024_07_31.zip'
        Write-Host 'Downloading pinned Microsoft DXC 1.8.2407 archive (no shader compile yet)...'
        $savedTls = [Net.ServicePointManager]::SecurityProtocol
        try {
            [Net.ServicePointManager]::SecurityProtocol = $savedTls -bor [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $DxcUrl -OutFile $DxcZip -UseBasicParsing -TimeoutSec 180
        } finally { [Net.ServicePointManager]::SecurityProtocol = $savedTls }
    }
    Assert-Hash $DxcZip $DxcArchiveHash
    $DxcRoot = Join-Path $Root 'dxc'
    Expand-Archive -LiteralPath $DxcZip -DestinationPath $DxcRoot
    $Dxc = Join-Path $DxcRoot 'bin\x64\dxc.exe'
    foreach ($name in @('dxc.exe','dxcompiler.dll','dxil.dll')) {
        $path = Join-Path (Split-Path -Parent $Dxc) $name
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing pinned DXC component: $name" }
        $digest = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
        "$digest  $name" | Out-File -LiteralPath (Join-Path $Evidence 'dxc-identities.txt') -Encoding ascii -Append
    }
    $DxcHash = (Get-FileHash -LiteralPath $Dxc -Algorithm SHA256).Hash.ToLowerInvariant()
    Invoke-Checked -Exe $Dxc -Arguments @('--version') -Log (Join-Path $Evidence 'dxc-version.log')

    $Stage = 'real stock calibration'
    Write-Host 'Running the three offline stock DXC arms; no GPU or CI is used.'
    $ExitCode = Invoke-Logged -Exe $Py -Arguments ($PyPrefix + @('-B',$Driver,'stock','--repo',$Repo,'--graph',$Graph,'--graph-sha256',$GraphHash,'--dxc',$Dxc,'--dxc-sha256',$DxcHash,'--out',$Results)) -Log (Join-Path $Evidence 'calibration.log')
    $Receipt = Join-Path $Results 'receipt.json'
    if (Test-Path -LiteralPath $Receipt -PathType Leaf) {
        $receiptData = Get-Content -LiteralPath $Receipt -Raw | ConvertFrom-Json
        if ($ExitCode -eq 0 -and $receiptData.outcome -ceq 'STOCK_CALIBRATION_ONLY') {
            $Outcome = 'STOCK_CALIBRATION_ONLY'
        } else { $ExitCode = 2 }
    } else { $ExitCode = 2 }
    $Completed = $true
    if ($Outcome -ne 'STOCK_CALIBRATION_ONLY') {
        Write-Warning 'Stock calibration blocked or inconclusive. Keep the first evidence; do not retry an unchanged failure.'
    }
    } # fresh compilation path
} catch {
    $ExitCode = 2
    $Outcome = 'BLOCKED'
    $Completed = $true
    "Stage: $Stage`r`n$($_.Exception.Message)" | Out-File -LiteralPath (Join-Path $Evidence 'first-failure.txt') -Encoding utf8
    Write-Warning "Blocked at $Stage : $($_.Exception.Message)"
} finally {
    if (-not $Completed) {
        $Outcome = 'INTERRUPTED_OR_INCOMPLETE'
        $ExitCode = 1
    }
    @("outcome=$Outcome", "stage=$Stage", "exit_code=$ExitCode", "head=$Head", "bundle_sha256=$BundleHash", "dxc_archive_sha256=$DxcArchiveHash", 'scope=local stock calibration only; no GPU/Stage 2/CI') | Out-File -LiteralPath (Join-Path $Evidence 'runner-result.txt') -Encoding ascii
    try {
        if (Test-Path -LiteralPath $ResultZip) { throw 'Refusing to overwrite an existing results archive.' }
        Compress-Archive -Path (Join-Path $Evidence '*') -DestinationPath $ResultZip -CompressionLevel Optimal
        Write-Host "Evidence ZIP: $ResultZip"
    } catch { Write-Warning "Could not compress evidence; original files retained: $Evidence" }
    Write-Host "Result: $Outcome (exit $ExitCode)"
    Write-Host "Evidence folder: $Evidence"
}
exit $ExitCode
