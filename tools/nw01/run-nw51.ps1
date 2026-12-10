# Windows PowerShell 5.1, stock Windows 11. No build tool activation.
[CmdletBinding()]
param(
    [string]$ArchivePath = "",
    [string]$ReceiptPath = "",
    [string]$WorkRoot = "",
    [switch]$VerifyBundle,
    [switch]$SelfTest
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1 -or $env:OS -ne "Windows_NT") {
    throw "Run this launcher using Windows PowerShell 5.1 (powershell.exe), not pwsh."
}

function Require([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

function Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Write-Json([string]$Path, $Value) {
    $tmp = "$Path.tmp"
    $json = ConvertTo-Json -InputObject $Value -Depth 20
    [IO.File]::WriteAllText($tmp, $json + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
    # A crash while replacing a transition must leave the preceding conservative record.
    if ([IO.File]::Exists($Path)) { [IO.File]::Replace($tmp, $Path, [NullString]::Value) }
    else { [IO.File]::Move($tmp, $Path) }
}

function Invoke-CheckedChild([string]$Program, [string[]]$Arguments, [string]$Log, [switch]$RequireJson) {
    # Native stderr is captured separately: a nonzero exit is never hidden by
    # a PowerShell pipeline, and a zero exit without required JSON is failure.
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        $stdout = @(& $Program @Arguments 2> "$Log.stderr")
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $previous }
    $text = $stdout -join [Environment]::NewLine
    [IO.File]::WriteAllText($Log, $text + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
    if ($code -ne 0) {
        $err = if (Test-Path -LiteralPath "$Log.stderr") { Get-Content -Raw -LiteralPath "$Log.stderr" } else { "" }
        throw "Child failed ($code): $Program; $err"
    }
    if ($RequireJson) {
        Require (-not [string]::IsNullOrWhiteSpace($text)) "Child did not emit required JSON."
        return ($text | ConvertFrom-Json)
    }
    if ($text) { Write-Host $text }
}

function Extract-CheckedZip([string]$Zip, [string]$Target) {
    # Closed, Windows-safe path handling. Do not follow ZIP symlinks, accept
    # duplicate case-insensitive names, or overwrite an existing destination.
    Require (-not (Test-Path -LiteralPath $Target)) "Extraction destination already exists."
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($Zip)
    $names = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    try {
        foreach ($entry in $archive.Entries) {
            $name = $entry.FullName
            $trim = $name.TrimEnd('/')
            Require ($trim -ne "" -and $name -notmatch '[\\:\x00-\x1f]' -and -not $name.StartsWith('/')) "Unsafe ZIP path: $name"
            foreach ($part in $trim.Split('/')) {
                Require ($part -ne "" -and $part -ne "." -and $part -ne ".." -and
                         $part -notmatch '[. ]$|[<>|?*"]' -and
                         $part -notmatch '^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)') "Unsafe ZIP component: $part"
            }
            Require ($names.Add($trim)) "Duplicate ZIP member: $name"
            $mode = ($entry.ExternalAttributes -shr 16) -band 0xF000
            Require ($mode -eq 0 -or $mode -eq 0x8000 -or $mode -eq 0x4000) "Unsupported ZIP member type: $name"
        }
        [IO.Compression.ZipFile]::ExtractToDirectory($Zip, $Target)
    } finally { $archive.Dispose() }
}

function Verify-Manifest([string]$Bundle) {
    $manifestPath = Join-Path $Bundle "bundle-manifest.json"
    Require (Test-Path -LiteralPath $manifestPath -PathType Leaf) "Bundle manifest missing."
    $manifest = Get-Content -Raw -LiteralPath $manifestPath | ConvertFrom-Json
    $declared = @($manifest.files.PSObject.Properties)
    $actual = @(Get-ChildItem -LiteralPath $Bundle -Recurse -Force -File)
    Require ($actual.Count -eq ($declared.Count + 1)) "Unexpected bundle file count."
    foreach ($item in $declared) {
        $rel = $item.Name
        Require ($rel -notmatch '(^/|\\|:|(^|/)\.\.(/|$))') "Unsafe manifest path."
        $path = Join-Path $Bundle $rel
        Require (Test-Path -LiteralPath $path -PathType Leaf) "Missing bundle member: $rel"
        Require ((Get-Item -LiteralPath $path).Length -eq $item.Value.bytes -and
                 (Sha256 $path) -ceq $item.Value.sha256) "Bundle member hash/size mismatch: $rel"
    }
    return $manifest
}

function Graphics-Capability {
    $items = @(Get-WindowsCapability -Online | Where-Object { $_.Name -like 'Tools.Graphics.DirectX*' })
    Require ($items.Count -eq 1) "Unable to identify unique Windows Graphics Tools capability."
    return $items[0]
}

function Record-Transition([string]$Action, [string]$Before, [string]$After, [bool]$Restart, [string]$Outcome, [string]$Path = "") {
    if (-not $Path) { $Path = Join-Path $script:work ("transition-" + [Guid]::NewGuid().ToString() + ".json") }
    Write-Json $Path @{
        action=$Action; before=$Before; after=$After; restart_needed=$Restart;
        outcome=$Outcome; utc=[DateTime]::UtcNow.ToString("o");
        campaign_id=$script:campaignId; archive_sha256=$script:archiveSha; boot_id=$script:bootId
    }
}

function Needs-Restart($Records, [string]$CampaignId, [string]$ArchiveSha, [string]$BootId) {
    $pending = $false
    foreach ($row in $Records) {
        Require ($row.campaign_id -ceq $CampaignId -and $row.archive_sha256 -ceq $ArchiveSha) "Foreign transition record."
        Require (-not [string]::IsNullOrWhiteSpace($row.boot_id)) "Missing transition boot identity."
        Require ($row.restart_needed -is [bool]) "Missing or invalid transition restart requirement."
        if ($row.restart_needed -eq $true -and $row.boot_id -ceq $BootId) { $pending = $true }
    }
    return $pending
}

function Invoke-FeatureTransition(
    [string]$Action, $Before,
    [scriptblock]$Operation = {
        param($kind, $capability)
        if ($kind -eq "install") { Add-WindowsCapability -Online -Name $capability.Name }
        else { Remove-WindowsCapability -Online -Name $capability.Name }
    },
    [scriptblock]$Probe = { Graphics-Capability }
) {
    Require ($Action -in @("install", "remove")) "Unknown Graphics Tools transition."
    $path = Join-Path $script:work ("transition-" + [Guid]::NewGuid().ToString() + ".json")
    # Unknown command outcome is conservatively restart-pending on this boot.
    # Record before touching the feature, even if the process is interrupted.
    Record-Transition $Action ([string]$Before.State) "unknown" $true "command_pending" $path
    try {
        $result = & $Operation $Action $Before
        Require ($null -ne $result -and $result.RestartNeeded -is [bool]) "Missing optional-feature restart result."
    } catch {
        Record-Transition $Action ([string]$Before.State) "unknown" $true ("command_failed_or_unknown: " + $_.Exception.Message) $path
        throw
    }
    $restart = [bool]$result.RestartNeeded
    # Persist the actual command result before the independently fallible probe.
    Record-Transition $Action ([string]$Before.State) "unknown" $restart "command_completed_probe_pending" $path
    try {
        $after = & $Probe
    } catch {
        Record-Transition $Action ([string]$Before.State) "unknown" $restart ("post_probe_failed: " + $_.Exception.Message) $path
        throw
    }
    Record-Transition $Action ([string]$Before.State) ([string]$after.State) $restart "command_completed" $path
    return @{after=$after; restart=$restart}
}

function Confirm-Transition([string]$Message) {
    return ((Read-Host ($Message + " Type YES to continue")) -ceq "YES")
}

function Invoke-Collector([string]$Command, [switch]$Json) {
    $log = Join-Path $script:work ("collector-" + $Command + "-" + [Guid]::NewGuid().ToString() + ".log")
    $args = @("-I", "-B", (Join-Path $script:bundle "nw51_bundle.py"), $Command,
              "--bundle", $script:bundle, "--receipt", $script:receiptFile, "--work", $script:work)
    return (Invoke-CheckedChild $script:python $args $log -RequireJson:$Json)
}

function Assert-NoReparseTree([string]$Root) {
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push($Root)
    while ($pending.Count -gt 0) {
        $item = Get-Item -LiteralPath ($pending.Pop()) -Force
        Require (-not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) "Refusing linked/reparse result path: $($item.FullName)"
        if ($item.PSIsContainer) {
            foreach ($child in @(Get-ChildItem -LiteralPath $item.FullName -Force)) { $pending.Push($child.FullName) }
        }
    }
}

function Write-ResultsZip {
    if (-not $script:work -or -not (Test-Path -LiteralPath $script:work -PathType Container)) { return }
    Assert-NoReparseTree $script:work
    # Do not publish unrelated files from a rejected/unowned work directory.
    if (-not (Test-Path -LiteralPath (Join-Path $script:work "campaign.json") -PathType Leaf)) {
        Write-Host "No accepted campaign directory; no results ZIP published."
        return
    }
    $zip = Join-Path (Split-Path -Parent $script:work) "NW51-results.zip"
    $tmp = Join-Path (Split-Path -Parent $script:work) ("NW51-results-" + [Guid]::NewGuid().ToString() + ".zip")
    [IO.Compression.ZipFile]::CreateFromDirectory($script:work, $tmp, [IO.Compression.CompressionLevel]::Optimal, $false)
    if (Test-Path -LiteralPath $zip) {
        $previous = Join-Path (Split-Path -Parent $script:work) ("NW51-results-previous-" + [Guid]::NewGuid().ToString() + ".zip")
        Move-Item -LiteralPath $zip -Destination $previous
    }
    Move-Item -LiteralPath $tmp -Destination $zip
    Write-Host "Private evidence ZIP: $zip"
}

$script:work = ""
$script:campaignAccepted = $false
$lock = $null
$temp = Join-Path ([IO.Path]::GetTempPath()) ("nw51-" + [Guid]::NewGuid().ToString("N").Substring(0,12))
New-Item -ItemType Directory -Path $temp | Out-Null
$code = 1
try {
    if ($SelfTest) {
        # Execute actual Windows PowerShell child processes, including failure
        # and missing output. No SDK, capability, GPU or physical-state claims.
        $exe = Join-Path $PSHOME "powershell.exe"
        $log = Join-Path $temp "child.log"
        $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes('Write-Output ''{"ok":true}''; exit 0'))
        $ok = Invoke-CheckedChild $exe @("-NoProfile","-NonInteractive","-EncodedCommand",$encoded) $log -RequireJson
        Require ($ok.ok -eq $true) "PS5.1 success child witness failed."
        foreach ($case in @(
            @{cmd="exit 37"; expected="Child failed (37)"},
            @{cmd="exit 0"; expected="did not emit required JSON"}
        )) {
            $caught = $false
            try { Invoke-CheckedChild $exe @("-NoProfile","-NonInteractive","-Command",$case.cmd) $log -RequireJson | Out-Null }
            catch { $caught = $_.Exception.Message.Contains($case.expected) }
            Require $caught "PS5.1 child failure/absent output was not rejected."
        }
        $transition = [pscustomobject]@{campaign_id="c";archive_sha256="a";boot_id="boot1";restart_needed=$true}
        Require (Needs-Restart @($transition) "c" "a" "boot1") "Pending reboot was not enforced."
        Require (-not (Needs-Restart @($transition) "c" "a" "boot2")) "Legitimate post-reboot resume rejected."
        $transition.restart_needed = $false
        Require (-not (Needs-Restart @($transition) "c" "a" "boot1")) "No-restart transition was incorrectly blocked."
        $caught = $false
        try { Needs-Restart @($transition) "foreign" "a" "boot1" | Out-Null }
        catch { $caught = $_.Exception.Message.Contains("Foreign transition") }
        Require $caught "Foreign transition was not rejected."
        $script:work = Join-Path $temp "transitions"
        New-Item -ItemType Directory -Path $script:work | Out-Null
        $script:campaignId = "c"; $script:archiveSha = "a"; $script:bootId = "boot1"
        foreach ($kind in @("install", "remove")) {
            $before = [pscustomobject]@{Name="synthetic";State="Installed"}
            $caught = $false
            try {
                Invoke-FeatureTransition $kind $before { [pscustomobject]@{RestartNeeded=$true} } { throw "synthetic probe failure" } | Out-Null
            } catch { $caught = $_.Exception.Message.Contains("synthetic probe failure") }
            Require $caught "Post-command probe failure was not retained."
            $rows = @(Get-ChildItem -LiteralPath $script:work -Filter "transition-*.json" | ForEach-Object { Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json })
            Require ($rows.Count -eq 1 -and $rows[0].outcome -like "post_probe_failed:*" -and $rows[0].restart_needed -eq $true) "Lost returned restart requirement."
            Require (Needs-Restart $rows "c" "a" "boot1") "Probe failure bypassed same-boot restart."
            Require (-not (Needs-Restart $rows "c" "a" "boot2")) "Probe failure blocked legitimate new boot."
            Remove-Item -LiteralPath (Get-ChildItem -LiteralPath $script:work -Filter "transition-*.json").FullName
        }
        $caught = $false
        try { Invoke-FeatureTransition "remove" $before { throw "unknown command outcome" } | Out-Null }
        catch { $caught = $_.Exception.Message.Contains("unknown command outcome") }
        Require $caught "Failed transition was not rejected."
        $rows = @(Get-ChildItem -LiteralPath $script:work -Filter "transition-*.json" | ForEach-Object { Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json })
        Require ($rows[0].outcome -like "command_failed_or_unknown:*" -and (Needs-Restart $rows "c" "a" "boot1")) "Unknown transition outcome was not blocked."
        Remove-Item -LiteralPath (Get-ChildItem -LiteralPath $script:work -Filter "transition-*.json").FullName
        Record-Transition "remove" "Installed" "Installed" $false "declined"
        $change = Invoke-FeatureTransition "remove" $before { [pscustomobject]@{RestartNeeded=$false} } { [pscustomobject]@{State="NotPresent"} }
        $rows = @(Get-ChildItem -LiteralPath $script:work -Filter "transition-*.json" | ForEach-Object { Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json })
        Require ($rows.Count -eq 2 -and -not $change.restart -and $change.after.State -eq "NotPresent" -and -not (Needs-Restart $rows "c" "a" "boot1")) "Declined/no-restart path incorrect."
        Add-Type -AssemblyName System.IO.Compression
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $badZip = Join-Path $temp "bad.zip"
        $z = [IO.Compression.ZipFile]::Open($badZip, [IO.Compression.ZipArchiveMode]::Create)
        try { $null = $z.CreateEntry("../escape.txt") } finally { $z.Dispose() }
        $caught = $false
        try { Extract-CheckedZip $badZip (Join-Path $temp "bad-extract") }
        catch { $caught = $_.Exception.Message.Contains("Unsafe ZIP component") }
        Require $caught "Unsafe ZIP path was not rejected."
        # Exercise a valid archive extraction under the operator path shape.
        $validZip = Join-Path $temp "valid archive.zip"
        $validDir = Join-Path $temp ("operator path " + [char]0x0142)
        $z = [IO.Compression.ZipFile]::Open($validZip, [IO.Compression.ZipArchiveMode]::Create)
        try {
            $entry = $z.CreateEntry("nested/fixture.txt")
            $writer = [IO.StreamWriter]::new($entry.Open(), [Text.UTF8Encoding]::new($false))
            try { $writer.Write("NW51") } finally { $writer.Dispose() }
        } finally { $z.Dispose() }
        Extract-CheckedZip $validZip $validDir
        Require ((Get-Content -Raw -LiteralPath (Join-Path $validDir "nested/fixture.txt")) -ceq "NW51") "Valid operator archive extraction failed."
        Write-Host "NW51 PS5.1 self-test PASS (no physical execution)"
        $code = 0
    } else {
        Require ($null -ne (Get-Command git.exe -CommandType Application -ErrorAction SilentlyContinue)) "Git for Windows is required (read-only source identity). No compiler/SDK is needed."
        if ($VerifyBundle) {
            Require ($env:GITHUB_ACTIONS -eq "true") "VerifyBundle is a hosted preflight only."
            $script:bundle = $PSScriptRoot
        } else {
            if (-not $ArchivePath) {
                $candidates = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter "nw51-qualification-*.zip" -File)
                Require ($candidates.Count -eq 1) "Supply exactly one qualification archive with -ArchivePath."
                $ArchivePath = $candidates[0].FullName
            }
            if (-not $ReceiptPath) { $ReceiptPath = Join-Path $PSScriptRoot "NW51-receipt.json" }
            $ArchivePath = (Resolve-Path -LiteralPath $ArchivePath).Path
            $script:receiptFile = (Resolve-Path -LiteralPath $ReceiptPath).Path
            $receipt = Get-Content -Raw -LiteralPath $script:receiptFile | ConvertFrom-Json
            Require ($receipt.sha256 -cmatch '^[0-9a-f]{64}$' -and (Sha256 $ArchivePath) -ceq $receipt.sha256) "Outer archive differs from the independently supplied GitHub receipt."
            $script:bundle = Join-Path $temp "bundle"
            Extract-CheckedZip $ArchivePath $script:bundle
            # This copy of the launcher must match the authenticated source
            # bundle. The external command must authenticate the outer archive
            # before extracting/executing the launcher on the first invocation.
            Require ((Sha256 $MyInvocation.MyCommand.Path) -ceq (Sha256 (Join-Path $script:bundle "run-nw51.ps1"))) "Launcher is not the authenticated archive member."
        }
        $manifest = Verify-Manifest $script:bundle
        $runtime = Join-Path $temp "python"
        Extract-CheckedZip (Join-Path $script:bundle "python-runtime.zip") $runtime
        $script:python = Join-Path $runtime "python.exe"
        Require (Test-Path -LiteralPath $script:python -PathType Leaf) "Packaged Python runtime is missing."
        if ($VerifyBundle) {
            Invoke-CheckedChild $script:python @("-I","-B",(Join-Path $script:bundle "nw51_bundle.py"),"verify","--bundle",$script:bundle) (Join-Path $temp "verify.log")
            $code = 0
        } else {
            Require ($manifest.identity.source -ceq $receipt.identity.source) "External receipt/source mismatch."
            $admin = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
            Require ($admin.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) "Open Windows PowerShell as Administrator for the optional Graphics Tools transition."
            if (-not $WorkRoot) {
                $WorkRoot = Join-Path (Split-Path -Parent $ArchivePath) ("NW51-work-" + $receipt.sha256.Substring(0,16))
            }
            $script:work = [IO.Path]::GetFullPath($WorkRoot).TrimEnd('\')
            $prefix = $script:work + "\"
            Require (-not $script:work.StartsWith($temp + "\",[StringComparison]::OrdinalIgnoreCase) -and
                     -not $ArchivePath.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) -and
                     -not $script:receiptFile.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) -and
                     $script:work -ne [IO.Path]::GetPathRoot($script:work).TrimEnd('\')) "Work directory must be separate from input files."
            New-Item -ItemType Directory -Path $script:work -Force | Out-Null
            Require (-not ((Get-Item -LiteralPath $script:work -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) "Work directory cannot be a reparse point."
            # Keep the lock outside the ZIP and hold it through publication.
            Assert-NoReparseTree $script:work
            $lock = [IO.File]::Open(($script:work + ".lock"), [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
            $state = Invoke-Collector "status" -Json
            $script:campaignAccepted = $true
            $script:campaignId = [string]$state.campaign_id
            $script:archiveSha = [string]$receipt.sha256
            $script:bootId = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToString("o")
            $transitions = @(Get-ChildItem -LiteralPath $script:work -Filter "transition-*.json" -File |
                ForEach-Object { Get-Content -Raw -LiteralPath $_.FullName | ConvertFrom-Json })
            $code = 2
            if (Needs-Restart $transitions $script:campaignId $script:archiveSha $script:bootId) {
                Write-Host "A recorded optional-feature change requires restart. Restart Windows and invoke the same command."
            } else {
                if (-not $state.stage1) {
                    $cap = Graphics-Capability
                    if ([string]$cap.State -ne "Installed") {
                        Require ([string]$cap.State -eq "NotPresent") "Graphics Tools transition is pending; restart and invoke the same command."
                        if (-not (Confirm-Transition "Install Windows Graphics Tools for the validation role?")) {
                            Record-Transition "install" ([string]$cap.State) ([string]$cap.State) $false "declined"
                        } else {
                            $change = Invoke-FeatureTransition "install" $cap
                            $after = $change.after
                            if ($change.restart -or [string]$after.State -ne "Installed") {
                                Write-Host "Restart Windows if required, then invoke the same command. Stage 1 is not passed."
                            } else { $cap = $after }
                        }
                    }
                    if ([string]$cap.State -eq "Installed") {
                        $result = Invoke-Collector "physical" -Json
                        Require ($result.stage -eq "stage1" -and $result.passed -eq $true) "Stage 1 did not produce successful evidence."
                        $state = Invoke-Collector "status" -Json
                    }
                }
                if ($state.stage1 -and -not $state.stage2) {
                    $cap = Graphics-Capability
                    if ([string]$cap.State -eq "Installed") {
                        if (-not (Confirm-Transition "Stage 1 verified. Remove Windows Graphics Tools for CleanSystem?")) {
                            Record-Transition "remove" ([string]$cap.State) ([string]$cap.State) $false "declined"
                        } else {
                            $change = Invoke-FeatureTransition "remove" $cap
                            $after = $change.after
                            if ($change.restart -or [string]$after.State -ne "NotPresent") {
                                Write-Host "Restart Windows if required, then invoke the same command. CleanSystem is not passed."
                            } else { $cap = $after }
                        }
                    }
                    if ([string]$cap.State -eq "NotPresent") {
                        Record-Transition "observe_clean_role" ([string]$cap.State) ([string]$cap.State) $false "observed"
                        $result = Invoke-Collector "clean" -Json
                        Require ($result.stage -eq "stage2" -and $result.passed -eq $true) "CleanSystem did not produce successful evidence."
                        $state = Invoke-Collector "status" -Json
                    }
                }
                if ($state.stage1 -and $state.stage2) {
                    Write-Host "Both measured NW-51 stages passed; coordinator evidence reconciliation is still required."
                    $code = 0
                } else {
                    Write-Host "Qualification incomplete; preserve results and invoke the same command after resolving the transition."
                }
            }
        }
    }
} catch {
    $code = 1
    $message = $_.Exception.Message
    if ($null -ne $lock -and $script:work -and (Test-Path -LiteralPath $script:work)) {
        Write-Json (Join-Path $script:work ("launcher-failure-" + [Guid]::NewGuid().ToString() + ".json")) @{
            error=$message; utc=[DateTime]::UtcNow.ToString("o")
        }
        Write-Host "Private failure diagnostics retained in: $script:work"
    }
    Write-Host "[NW51] FAILED: $message" -ForegroundColor Red
} finally {
    try {
        if ($null -ne $lock -and $script:campaignAccepted -and $script:work) { Write-ResultsZip }
    } catch { $code = 1; Write-Host "Evidence ZIP failure: $($_.Exception.Message)" -ForegroundColor Red }
    finally { if ($null -ne $lock) { $lock.Dispose() } }
    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
}
exit $code
