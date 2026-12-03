# PowerShell 5.1. From the extracted probe artifact, on an attached UHD display.
# Only uses its three sibling executables. No driver change, network or installation.
[CmdletBinding()]param([string]$PresentMon = '',[switch]$KeepFullFrames)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$receiptPath=Join-Path $root 'build-receipt.json'
$receipt=Get-Content -LiteralPath $receiptPath -Raw | ConvertFrom-Json
if($receipt.schema -ne 1 -or $receipt.pr -ne 70 -or $receipt.pr_head -notmatch '^[a-f0-9]{40}$' -or
   (Get-FileHash -LiteralPath $PSCommandPath -Algorithm SHA256).Hash -ine $receipt.script_sha256) { throw 'Diagnostic collector does not match the build receipt' }
$heights = @(1080,1440,2160)
foreach($h in $heights) {
    $profile="${h}p"; $bin=Join-Path $root "nw_cube_probe_${h}p.exe"
    if((Get-FileHash -LiteralPath $bin -Algorithm SHA256).Hash -ine $receipt.profiles.$profile.probe_exe_sha256) { throw "$h probe executable does not match the build receipt" }
}
if($PresentMon) { $PresentMon = (Resolve-Path -LiteralPath $PresentMon).Path }
$runName = 'nw21-result-' + [guid]::NewGuid().ToString('N').Substring(0,12)
$work = (New-Item -ItemType Directory -Path (Join-Path $root $runName)).FullName
$return = (New-Item -ItemType Directory -Path (Join-Path $work 'return')).FullName
Copy-Item -LiteralPath $receiptPath -Destination (Join-Path $return 'build-receipt.json')
$summary = [System.Collections.Generic.List[object]]::new()
function Invoke-Cube([int]$Height,[string]$Case,[string[]]$Arguments,[bool]$CollectPresent=$false) {
    $bin = Join-Path $root "nw_cube_probe_${Height}p.exe"
    $out = Join-Path $return "$Case.log"
    $err = Join-Path $return "$Case.stderr.log"
    Write-Host "Running $Case"
    $p = Start-Process -FilePath $bin -ArgumentList $Arguments -WorkingDirectory $work -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
    $pm = $null
    try {
        if($PresentMon -and $CollectPresent) {
            # Output name relative to controlled working dir avoids quoting arbitrary local paths.
            $csvName = "$Case.presentmon.csv"
            $pm = Start-Process -FilePath $PresentMon -WorkingDirectory $return -ArgumentList @('--process_id',"$($p.Id)",'--timed','300','--terminate_after_timed','--terminate_on_proc_exit','--output_file',$csvName,'--v2_metrics','--no_console_stats','--qpc_time_ms','--session_name',("NW21-"+$p.Id)) -PassThru -RedirectStandardOutput (Join-Path $work "$Case.pm.out") -RedirectStandardError (Join-Path $work "$Case.pm.err")
        }
        if(-not $p.WaitForExit(360000)) { throw "$Case timed out" }
        $p.WaitForExit()
        if($p.ExitCode -ne 0) { throw "$Case exited $($p.ExitCode): $(Get-Content -LiteralPath $err -Tail 4)" }
        if($pm -and (-not $pm.WaitForExit(20000) -or $pm.ExitCode -ne 0 -or -not (Test-Path (Join-Path $return $csvName)))) { throw 'PresentMon collection did not finish normally' }
        $lines = @(Get-Content -LiteralPath $out)
        if(-not ($lines -match '^NW21_DIAGNOSTIC_VARIANT=') -or -not ($lines -match ('^NW21_NATIVE=.* render:' + (switchWidth $Height) + 'x' + $Height + ' .*native_extent:1'))) { throw "$Case lacks native-size or variant receipt" }
        return $lines
    } finally {
        if (-not $p.HasExited) { $p.Kill(); $p.WaitForExit() }
        if ($pm -and -not $pm.HasExited) { $pm.Kill(); $pm.WaitForExit() }
    }
}
function switchWidth([int]$Height) { return @{1080=1920;1440=2560;2160=3840}[$Height] }
function Crop-At([byte[]]$Bytes,[int]$W,[int]$H,[int]$Start,[string]$Name,[int]$Left,[int]$Top,[int]$Cw,[int]$Ch) {
    $header = [Text.Encoding]::ASCII.GetBytes("P6`n$Cw $Ch`n255`n")
    $dest = [IO.File]::Open((Join-Path $return "$Name.ppm"),[IO.FileMode]::CreateNew)
    try {
        $dest.Write($header,0,$header.Length)
        for ($dy=0;$dy -lt $Ch;$dy++) { $dest.Write($Bytes,$Start+3*($Left+($Top+$dy)*$W),3*$Cw) }
    } finally { $dest.Dispose() }
}
function Get-Capture([int]$H,[string]$Mode,[int]$Tick,[bool]$KeepCrops) {
    $case="p$H-$Mode-$Tick"
    $null=New-Item -ItemType Directory -Path (Join-Path $work $case)
    $lines=Invoke-Cube $H $case @('--capture-native-variant',$Mode,"$Tick",$case)
    $readback=@($lines -match '^NW21_READBACK=')
    if($readback.Count -ne 1 -or $readback[0] -notmatch "tick:$Tick .*rgba8_sha256:([a-f0-9]{64}) ") { throw "$case missing readback" }
    $hash=$Matches[1]; $image=Join-Path (Join-Path $work $case) "$Tick.ppm"
    if($KeepCrops) {
        $b=[IO.File]::ReadAllBytes($image); $w=switchWidth $H
        $expected=[Text.Encoding]::ASCII.GetBytes("P6`n$w $H`n255`n")
        if($b.Length -ne $expected.Length+$w*$H*3 -or [Text.Encoding]::ASCII.GetString($b,0,$expected.Length) -cne [Text.Encoding]::ASCII.GetString($expected)) { throw 'unexpected PPM format' }
        # Matched normalized locations across profiles, always saved without resizing.
        foreach($xy in @(@(0.059,(72.0/562),64,64,'left-join'),@(0.473,(423.0/562),64,64,'lower-join'),@(0.473,(423.0/562),256,144,'lower-join-context'))) {
            $cw=[int][Math]::Round($xy[2]*$H/1440.0); $ch=[int][Math]::Round($xy[3]*$H/1440.0)
            $x=[int][Math]::Round($xy[0]*$w)-[int][Math]::Floor($cw/2)
            $y=[int][Math]::Round($xy[1]*$H)-[int][Math]::Floor($ch/2)
            Crop-At $b $w $H $expected.Length "$case-$($xy[4])-x$x-y$y" $x $y $cw $ch
        }
    }
    # Only remove the fresh invocation's own frame, never inputs or other results.
    if(-not $KeepFullFrames) { [IO.File]::Delete($image) }
    return $hash
}
function Add-Timings([string[]]$Lines,[string]$Case) {
    $samples=@{}; $perTick=@{}; $frameCount=0
    foreach($line in $Lines) {
        if($line -match '^NW_GPU_STAGE_V1=(\d+),(\d+),([a-z_]+),(\d+),(\d+),(\d+),(\d+),(\d+),(\d+)$') {
            $frame=$Matches[1];$tick=$Matches[2];$kind=$Matches[3];$sid=$Matches[5]
            $ms=1000.0*([double]$Matches[8]-[double]$Matches[7])/[double]$Matches[9]
            if($kind -eq 'frame') {
                if(-not $perTick.ContainsKey($tick)) { $perTick[$tick]=0 }
                $perTick[$tick]++
                $samples[$frame]=($perTick[$tick] -gt 2)
                if($samples[$frame]) { $frameCount++ }
            }
            if($samples[$frame] -and ($kind -eq 'frame' -or ($kind -eq 'dispatch' -and @('71','92','148','169') -contains $sid))) {
                $summary.Add([ordered]@{kind='warm_ms';case=$Case;tick=$tick;frame=$frame;stage=$kind;shader=$sid;ms=$ms})
            }
        }
    }
    if($frameCount -ne 49 -or $perTick.Count -ne 7 -or @($perTick.Values | Where-Object { $_ -ne 9 }).Count -ne 0) { throw "$Case missing timestamped GPU frames" }
}
function Add-Cadence([string[]]$Lines,[string]$Case) {
    $freq=0; $prev=0; $lastCue=-1; $groups=@{}
    foreach($line in $Lines) {
        if($line -match '^NW21_CADENCE=app_present_return qpc_frequency:(\d+) count:(\d+)$') { $freq=[double]$Matches[1] }
        if($line -match '^NW21_APP_PRESENT=(\d+),(\d+),(\d+)$') {
            $cue=[int]$Matches[2];$q=[long]$Matches[3]
            if($freq -le 0 -or ($prev -ne 0 -and $q -le $prev)) { throw "$Case invalid QPC stream" }
            if($cue -eq $lastCue) {
                if(-not $groups.ContainsKey($cue)) { $groups[$cue]=[System.Collections.Generic.List[double]]::new() }
                $groups[$cue].Add(1000.0*($q-$prev)/$freq)
            }
            $prev=$q; $lastCue=$cue
        }
    }
    foreach($cue in $groups.Keys) {
        $v=@($groups[$cue] | Sort-Object); $n=$v.Count
        $summary.Add([ordered]@{kind='app_present_return_ms';case=$Case;cue=$cue;count=$n;p50=$v[[int][Math]::Ceiling(.50*$n)-1];p95=$v[[int][Math]::Ceiling(.95*$n)-1];p99=$v[[int][Math]::Ceiling(.99*$n)-1]})
    }
}
try {
    foreach($h in $heights) {
        foreach($tick in @(2962292,2963092)) {
            foreach($mode in @('ao-baseline','ao-bypass','ao-orientation','ao-taps')) {
                $hash=Get-Capture $h $mode $tick $true
                $summary.Add([ordered]@{kind='ao_capture';height=$h;mode=$mode;tick=$tick;sha256=$hash})
            }
        }
    }
    foreach($tick in @(2798143,2962292,3126438,3620240,6747444,7405731,10121165)) {
        $a=Get-Capture 2160 baseline $tick $false
        $b=Get-Capture 2160 near-first $tick $false
        $summary.Add([ordered]@{kind='full_frame_parity';tick=$tick;baseline=$a;candidate=$b;equal=($a -ceq $b)})
        if($a -cne $b) { throw "Candidate differs from the accepted rendering at $tick; no performance promotion" }
    }
    # Separate runs (fresh process per mode), then reverse order to reduce drift.
    $round=0
    foreach($mode in @('baseline','trace-witness','near-first','near-first','trace-witness','baseline')) {
        $round++;$case="warm-$round-$mode"
        $l=Invoke-Cube 2160 $case @('--profile-native-variant',$mode)
        if (@($l -match '^NW21_WARM_SAMPLE=.*measured:1$').Count -ne 49) { throw "$case missing fixed-tick samples" }
        Add-Timings $l $case
    }
    foreach($mode in @('baseline','near-first')) {
        $case="play-$mode"
        $l=Invoke-Cube 2160 $case @('--play-cadence-variant',$mode) $true
        if(-not ($l -match '^NW20_PLAYBACK=natural .*visible_cues:15 .*closing_caption_presented:1') -or -not ($l -match '^NW20_LAST_CUE=14 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0') -or @($l -match '^NW21_APP_PRESENT=').Count -lt 2) { throw "$case incomplete playback" }
        Add-Cadence $l $case
    }
    $summary.Add([ordered]@{kind='complete';success=$true;presentmon=[bool]$PresentMon})
} catch {
    $summary.Add([ordered]@{kind='failure';detail=$_.Exception.Message})
    throw
} finally {
    $summary | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 (Join-Path $return 'summary.json')
    $zip=Join-Path $root "$runName.zip"
    Compress-Archive -Path (Join-Path $return '*') -DestinationPath $zip -CompressionLevel Optimal
    Write-Host "Return only: $zip"
}
