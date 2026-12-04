# PowerShell 5.1. From the extracted probe artifact, on an attached UHD display.
# Only uses the executable profiles in its bound receipt. No driver change, network or installation.
[CmdletBinding()]param([string]$PresentMon = '',[switch]$KeepFullFrames)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
# Own the live process and redirected handles. Windows PowerShell 5.1's
# Start-Process -PassThru can return a Process whose ExitCode is blank despite
# a completed callback and intact output. Do not infer success from stdout.
function Start-NW21ProbeChild([string]$File,[string[]]$Arguments,[string]$Directory,[string]$Out,[string]$Err) {
    $psi=[Diagnostics.ProcessStartInfo]::new()
    $psi.FileName=$File
    $psi.WorkingDirectory=$Directory
    # Framework ProcessStartInfo has no ArgumentList. These are controlled
    # single tokens; executable and working paths are separate properties.
    if(@($Arguments | Where-Object { [string]::IsNullOrEmpty($_) -or $_ -match '[\s"]' }).Count -ne 0) { throw 'Nonliteral probe argument' }
    $psi.Arguments=$Arguments -join ' '
    $psi.UseShellExecute=$false
    $psi.CreateNoWindow=$true
    $psi.RedirectStandardOutput=$true
    $psi.RedirectStandardError=$true
    $p=[Diagnostics.Process]::new()
    $p.StartInfo=$psi
    $child=[pscustomobject]@{
        Process=$p; Started=$false; Out=$null; Err=$null; OutCopy=$null; ErrCopy=$null
    }
    try {
        # Avoid holding small partial crash/timeout logs in a managed buffer.
        $child.Out=[IO.FileStream]::new($Out,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read,1,$true)
        $child.Err=[IO.FileStream]::new($Err,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read,1,$true)
        if(-not $p.Start()) { throw 'Could not start probe process' }
        $child.Started=$true
        $null=$p.Handle # keep the launch handle until after reading ExitCode
        $child.OutCopy=$p.StandardOutput.BaseStream.CopyToAsync($child.Out)
        $child.ErrCopy=$p.StandardError.BaseStream.CopyToAsync($child.Err)
        return $child
    } catch {
        Stop-NW21ProbeChild $child
        throw
    }
}
function Complete-NW21ProbeChild($Child,[ValidateRange(1,600000)][int]$TimeoutMs,[string]$Case) {
    $deadline=[Diagnostics.Stopwatch]::StartNew()
    if(-not $Child.Process.WaitForExit($TimeoutMs)) { throw "$Case timed out waiting for the child process" }
    $code=$Child.Process.ExitCode
    if($code -isnot [int]) { throw "$Case returned no numeric native exit code" }
    $left=[int][Math]::Max(1,$TimeoutMs-$deadline.ElapsedMilliseconds)
    $streams=[Threading.Tasks.Task[]]@($Child.OutCopy,$Child.ErrCopy)
    if(-not [Threading.Tasks.Task]::WaitAll($streams,$left)) { throw "$Case timed out draining child logs" }
    $Child.Out.Flush()
    $Child.Err.Flush()
    return $code
}
function Stop-NW21ProbeChild($Child) {
    if($null -eq $Child) { return }
    # Called on every path, including a failed observer launch or deadline.
    try {
        if($Child.Started -and -not $Child.Process.HasExited) {
            $Child.Process.Kill()
            $null=$Child.Process.WaitForExit(2000)
        }
    } catch {
        Write-Warning "Unable to terminate a probe child: $_"
    } finally {
        if($Child.Started -and $Child.OutCopy -and $Child.ErrCopy) {
            try { $null=[Threading.Tasks.Task]::WaitAll([Threading.Tasks.Task[]]@($Child.OutCopy,$Child.ErrCopy),2000) } catch {
                Write-Warning "A probe log could not be fully drained: $_"
            }
        }
        try { $Child.Process.Dispose() } finally {
            if($Child.Out) { $Child.Out.Dispose() }
            if($Child.Err) { $Child.Err.Dispose() }
        }
    }
}

# .NET Framework on Windows PowerShell 5.1 provides this even when the
# parent PowerShell 7 process has a runner-specific module search path.
function Get-NW21Sha256([string]$Path) {
    $algorithm=[Security.Cryptography.SHA256]::Create()
    try {
        $file=[IO.File]::OpenRead($Path)
        try {
            return ([BitConverter]::ToString($algorithm.ComputeHash($file))).Replace('-','').ToLowerInvariant()
        } finally { $file.Dispose() }
    } finally { $algorithm.Dispose() }
}

$root = $PSScriptRoot
$receiptPath=Join-Path $root 'build-receipt.json'
$receipt=Get-Content -LiteralPath $receiptPath -Raw | ConvertFrom-Json
if($receipt.schema -ne 1 -or $receipt.pr -ne 70 -or $receipt.pr_head -notmatch '^[a-f0-9]{40}$' -or
   (Get-NW21Sha256 $PSCommandPath) -ine $receipt.script_sha256) { throw 'Diagnostic collector does not match the build receipt' }
$focus=$receipt.PSObject.Properties['scope'] -and $receipt.scope -eq 'c_break_ab'
$playback=$receipt.PSObject.Properties['scope'] -and $receipt.scope -cin @('c_break_playback','ordinary_uhd_playback')
$preHeight=$receipt.PSObject.Properties['scope'] -and $receipt.scope -eq 'pre_height_ab'
$postStage=$receipt.PSObject.Properties['scope'] -and $receipt.scope -ceq 'post_split_stage_diagnosis'
$postTap=$receipt.PSObject.Properties['scope'] -and $receipt.scope -ceq 'post_primary_tap_diagnosis'
$postRow=$receipt.PSObject.Properties['scope'] -and $receipt.scope -ceq 'post_ab_row'
$sixCue=$receipt.PSObject.Properties['scope'] -and $receipt.scope -ceq 'six_cue_uhd'
$postPacket=$receipt.PSObject.Properties['scope'] -and $receipt.scope -ceq 'post_ab_packet_diagnosis'
$postSplit=$receipt.PSObject.Properties['scope'] -and $receipt.scope -cin @('post_split_diagnosis','post_split_stage_diagnosis','post_primary_tap_diagnosis','post_ab_packet_diagnosis')
$heights = if($focus -or $playback -or $preHeight -or $postSplit -or $postRow -or $sixCue) { @(2160) } else { @(1080,1440,2160) }
if(-not $postRow -and -not $sixCue) {
    foreach($h in $heights) {
        $profile="${h}p"
        $bin=if($playback) { Join-Path $root 'the-cube.exe' } else { Join-Path $root "nw_cube_probe_${h}p.exe" }
        $digest=if($playback) { $receipt.profiles.$profile.shipping_exe_sha256 } else { $receipt.profiles.$profile.probe_exe_sha256 }
        if($digest -cnotmatch '^[a-f0-9]{64}$' -or (Get-NW21Sha256 $bin) -ine $digest) { throw "$h executable does not match the build receipt" }
    }
}
if($PresentMon -and -not $postRow -and -not $sixCue) { $PresentMon = (Resolve-Path -LiteralPath $PresentMon).Path }
$runName = 'nw21-result-' + [guid]::NewGuid().ToString('N').Substring(0,12)
$work = (New-Item -ItemType Directory -Path (Join-Path $root $runName)).FullName
$return = (New-Item -ItemType Directory -Path (Join-Path $work 'return')).FullName
Copy-Item -LiteralPath $receiptPath -Destination (Join-Path $return 'build-receipt.json')
$summary = [System.Collections.Generic.List[object]]::new()
$postAdapterIdentity=$null
function Invoke-Cube([int]$Height,[string]$Case,[string[]]$Arguments,[bool]$CollectPresent=$false,[bool]$ExpectNative=$true) {
    $bin = if($playback) { Join-Path $root 'the-cube.exe' } else { Join-Path $root "nw_cube_probe_${Height}p.exe" }
    $out = Join-Path $return "$Case.log"
    $err = Join-Path $return "$Case.stderr.log"
    Write-Host "Running $Case"
    $cube=$null
    $pm=$null
    try {
        $cube=Start-NW21ProbeChild $bin $Arguments $work $out $err
        if($PresentMon -and $CollectPresent) {
            $pidOfCube=$cube.Process.Id
            $csvName="$Case.presentmon.csv"
            $pmArgs=@('--process_id',"$pidOfCube",'--timed','300','--terminate_after_timed','--terminate_on_proc_exit','--output_file',$csvName,'--v2_metrics','--no_console_stats','--qpc_time_ms','--session_name',"NW21-$pidOfCube")
            $pm=Start-NW21ProbeChild $PresentMon $pmArgs $return (Join-Path $return "$Case.presentmon.log") (Join-Path $return "$Case.presentmon.stderr.log")
        }
        $code=Complete-NW21ProbeChild $cube 360000 $Case
        if($code -ne 0) { throw "$Case exited ${code}: $((Get-Content -LiteralPath $err -Tail 4) -join ' ')" }
        if($pm) {
            $pmCode=Complete-NW21ProbeChild $pm 20000 "$Case PresentMon"
            if($pmCode -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $return $csvName) -PathType Leaf)) {
                throw "$Case PresentMon did not finish normally (exit $pmCode)"
            }
        }
        $lines = @(Get-Content -LiteralPath $out)
        if((-not $playback -and -not ($lines -match '^NW21_DIAGNOSTIC_VARIANT=')) -or ($ExpectNative -and -not ($lines -match ('^NW21_NATIVE=.* render:' + (switchWidth $Height) + 'x' + $Height + ' .*native_extent:1')))) { throw "$Case lacks native-size or variant receipt" }
        $paired=($postStage -and $Arguments[0] -cin @('--probe-post-split-stages','--compare-post-split-display')) -or
            ($postTap -and $Arguments[0] -ceq '--probe-post-primary-taps') -or
            ($postPacket -and $Arguments[0] -ceq '--probe-post-ab-packet')
        if($paired) { return $lines }
        if($preHeight -or $postSplit -or $postRow) {
            $arm=if($postRow) { $Arguments[1] } else { $Arguments[2] }
            $baseArm=if($postSplit -or $postRow) { 'post-baseline' } else { 'pre-height-baseline' }
            $expected=@()
            if($arm -cne $baseArm) {
                $key=if($postRow) { 'post-ab' } else { $Arguments[1] }
                $map=if($postSplit -or $postRow) { $receipt.post_probe.cues.$key.variants } else { $receipt.height_probe.cues.$key.variants }
                $expected=@($map.PSObject.Properties | Where-Object { $_.Name -clike "${arm}:*" })
                $deltaCount=if($postRow) { 1 } else { 2 }
                if($expected.Count -ne $deltaCount) { throw "$Case lacks the expected DXIL identities" }
            }
            $package=$receipt.profiles.'2160p'.production_nwp_sha256
            $idLine="NW21_DIAGNOSTIC_VARIANT=$arm baseline_package_sha256:$package modified_shaders:$($expected.Count)"
            if(@($lines -ceq $idLine).Count -ne 1 -or @($lines -cmatch '^NW21_SHADER_DELTA=').Count -ne $expected.Count) {
                throw "$Case has an unbound package or variant"
            }
            foreach($record in $expected) {
                $slot=$record.Name.Split(':')[1]
                $delta="NW21_SHADER_DELTA=id:$slot from:$($record.Value.ordinary) to:$($record.Value.replacement)"
                if(@($lines -ceq $delta).Count -ne 1) { throw "$Case has a stale or incorrect shader replacement" }
            }
            if($postSplit -or $postRow) {
                $native=@($lines -cmatch '^NW21_NATIVE=')
                $adapter=@($lines -cmatch '^NW21_ADAPTER=')
                $key=if($postRow) { 'post-ab' } else { $Arguments[1] }
                $cue=$receipt.post_probe.cues.$key
                $firstTick=if($Arguments[0] -cin @('--verify-post-split','--verify-post-ab-row')) { $cue.sequence[0] } else { $cue.tick }
                $geometry='^NW21_NATIVE=tick:'+$firstTick+' render:3840x2160 output_rgba32f_bytes:132710400 display:3840x2160 backbuffer:3840x2160 buffer_count:\d+ dxgi_source:3840x2160 client:3840x2160 .* monitor_contains_client:1 native_extent:1 presented:[1-9]\d* package_sha256:'+$package+'$'
                if($native.Count -ne 1 -or $native[0] -cnotmatch $geometry -or $adapter.Count -ne 1 -or
                   $adapter[0] -cnotmatch '^NW21_ADAPTER=(vendor:[0-9A-F]{4} device:[0-9A-F]{4} name:".*" driver:[^ ]+) software:0 ') {
                    throw "$Case is not the native hardware UHD probe at the admitted tick"
                }
                $identity=$Matches[1]
                if(($postStage -or $postTap -or $postPacket -or $postRow) -and $identity -cnotmatch '^vendor:10DE device:2C05 name:".*" driver:32\.0\.16\.1088$') {
                    throw "$Case does not use the adapter and driver of the retained ordinary measurement"
                }
                if($script:postAdapterIdentity -and $identity -cne $script:postAdapterIdentity) {
                    throw "$Case adapter or driver differs from the first ordinary run"
                }
                $script:postAdapterIdentity=$identity
            }
        }
        return $lines
    } finally {
        try { Stop-NW21ProbeChild $pm } finally { Stop-NW21ProbeChild $cube }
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
    if($readback.Count -ne 1) { throw "$case missing unique readback" }
    $match=[regex]::Match($readback[0],"tick:$Tick .*rgba8_sha256:([a-f0-9]{64}) ")
    if(-not $match.Success) { throw "$case invalid readback tick or hash" }
    $hash=$match.Groups[1].Value
    $image=Join-Path (Join-Path $work $case) "$Tick.ppm"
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
function Add-ShippingCadence([string[]]$Lines,[string]$PackageSha,[string]$ScoreSha) {
    $native=@($Lines -cmatch '^NW21_NATIVE=')
    $adapter=@($Lines -cmatch '^NW21_ADAPTER=')
    $audio=@($Lines -cmatch '^NW20_AUDIO_FORMAT=')
    $natural=@($Lines -cmatch '^NW20_PLAYBACK=')
    $last=@($Lines -cmatch '^NW20_LAST_CUE=')
    $cues=@($Lines -cmatch '^NW20_PRESENTED_CUE=')
    $clock=@($Lines -cmatch '^NW21_CADENCE=')
    $raw=@($Lines -cmatch '^NW21_APP_PRESENT=')
    if($PackageSha -cnotmatch '^[a-f0-9]{64}$' -or $ScoreSha -cnotmatch '^[a-f0-9]{64}$' -or
       $native.Count -ne 1 -or $native[0] -cnotmatch ('^NW21_NATIVE=tick:0 render:3840x2160 output_rgba32f_bytes:132710400 display:3840x2160 backbuffer:3840x2160 buffer_count:\d+ dxgi_source:3840x2160 client:3840x2160 .* monitor_contains_client:1 native_extent:1 presented:1 package_sha256:'+$PackageSha+'$') -or
       $adapter.Count -ne 1 -or $adapter[0] -cnotmatch '^NW21_ADAPTER=.* software:0 ' -or
       $audio.Count -ne 1 -or $audio[0] -cne "NW20_AUDIO_FORMAT=NWAS4 NW20_SCORE_SHA256=$ScoreSha" -or
       $natural.Count -ne 1 -or $natural[0] -cnotmatch '^NW20_PLAYBACK=natural tick:\d+ visible_cues:15 coda:0 presentation_end_tick:10368023 closing_caption_presented:1$' -or
       $last.Count -ne 1 -or $last[0] -cne 'NW20_LAST_CUE=14 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0' -or
       $cues.Count -ne 15 -or @($Lines -cmatch '^NW21_DIAGNOSTIC_VARIANT=').Count -ne 0) {
        throw 'Ordinary native UHD playback, all cues, or continuous audio were not verified'
    }
    for($i=0;$i -lt 15;$i++) {
        if($cues[$i] -cnotmatch "^NW20_PRESENTED_CUE=cue:${i} name:") { throw "Invalid presented cue sequence at $i" }
    }
    if($clock.Count -ne 1 -or $clock[0] -cnotmatch '^NW21_CADENCE=app_present_return qpc_frequency:(\d+) count:(\d+)$') {
        throw 'Missing unique application Present-return timing header'
    }
    $freq=[long]$Matches[1];$count=[int]$Matches[2]
    if($freq -le 0 -or $count -ne $raw.Count -or $count -lt 2) { throw 'Incomplete application Present-return sample count' }
    $windows=@(
        @{name='c_break';start=4608011;end=6418299},
        @{name='slow-1';start=4800000;end=5100000},
        @{name='slow-2';start=5450000;end=5600000}
    )
    foreach($w in $windows) { $w['samples']=[System.Collections.Generic.List[double]]::new() }
    $prevTick=-1L;$prevQpc=0L;$prevCue=-1
    foreach($line in $raw) {
        if($line -cnotmatch '^NW21_APP_PRESENT=(\d+),(\d+),(\d+)$') { throw 'Malformed application Present-return row' }
        $tick=[long]$Matches[1];$cue=[int]$Matches[2];$qpc=[long]$Matches[3]
        if($tick -le $prevTick -or $qpc -le $prevQpc -or $cue -lt $prevCue -or $cue -gt 14 -or
           (($cue -eq 8) -ne ($tick -ge 4608011 -and $tick -lt 6418300))) { throw 'Invalid application clock, cue, or QPC order' }
        if($cue -eq 8 -and $prevCue -eq 8) {
            foreach($w in $windows) {
                if($prevTick -ge $w.start -and $tick -le $w.end) {
                    $w.samples.Add(1000.0*($qpc-$prevQpc)/$freq)
                }
            }
        }
        $prevTick=$tick;$prevCue=$cue;$prevQpc=$qpc
    }
    foreach($w in $windows) {
        $v=@($w.samples | Sort-Object);$n=$v.Count
        if($n -lt 2) { throw "Insufficient same-cue intervals in $($w.name)" }
        $summary.Add([ordered]@{kind='app_present_return_ms';window=$w.name;cue=8;start_tick=$w.start;end_tick=$w.end;
            count=$n;p50=$v[[int][Math]::Ceiling(.50*$n)-1];p95=$v[[int][Math]::Ceiling(.95*$n)-1]})
    }
    $summary.Add([ordered]@{kind='shipping_playback';native_width=3840;native_height=2160;present_returns=$count;
        package_sha256=$PackageSha;score_sha256=$ScoreSha;audio_underruns=0;audio_clock_discontinuities=0;visible_cues=15;
        closing_caption_presented=1;metric='application Present return, not display scanout'})
}
function Add-PreHeightTimings([string[]]$Lines,[string]$Case,$Cue) {
    $ticks=@([long]$Cue.slow,[long]$Cue.other)
    $q=@{};$frameCount=@{};$measured=@{};$groups=@{};$seen=@{}
    $expected=@{}
    foreach($dispatch in @($Cue.dispatches)) {
        $expected["$($dispatch.instruction)/$($dispatch.shader)"]=$true
    }
    if($expected.Count -lt 2) { throw "$Case incomplete admitted dispatch inventory" }
    foreach($line in $Lines) {
        if($line -cnotmatch '^NW_GPU_STAGE_V1=(\d+),(\d+),([a-z_]+),(\d+),(\d+),(\d+),(\d+),(\d+),(\d+)$') { continue }
        $frame=[long]$Matches[1];$tick=[long]$Matches[2];$kind=$Matches[3]
        $inst=[long]$Matches[4];$shader=[int]$Matches[5];$freq=[decimal]$Matches[9]
        $elapsed=[decimal]$Matches[8]-[decimal]$Matches[7]
        if($ticks -notcontains $tick -or $freq -le 0 -or $elapsed -lt 0) { throw "$Case invalid timestamp row" }
        if($kind -eq 'frame') {
            if($elapsed -eq 0 -or $inst -ne 4294967295 -or $shader -ne 0 -or $measured.ContainsKey($frame)) { throw "$Case invalid whole-frame timestamp" }
            if(-not $frameCount.ContainsKey($tick)) { $frameCount[$tick]=0 }
            $frameCount[$tick]++
            $measured[$frame]=$frameCount[$tick] -gt 2
            $q[$frame]=$tick
        }
        if(-not $measured.ContainsKey($frame) -or $q[$frame] -ne $tick) { throw "$Case orphan GPU timestamp" }
        if($kind -eq 'dispatch') {
            if(-not $expected.ContainsKey("$inst/$shader") -or $seen.ContainsKey("$frame/$inst/$shader")) {
                throw "$Case dispatch differs from the exact ordinary programme"
            }
            $seen["$frame/$inst/$shader"]=$true
        }
        if(-not $measured[$frame] -or $kind -notin @('frame','dispatch')) { continue }
        $key="$tick/$kind/$inst/$shader"
        if(-not $groups.ContainsKey($key)) { $groups[$key]=[System.Collections.Generic.List[double]]::new() }
        $groups[$key].Add(1000.0*[double]$elapsed/[double]$freq)
    }
    if($seen.Count -ne 18*$expected.Count) { throw "$Case missing one or more ordinary GPU stages" }
    foreach($tick in $ticks) {
        if($frameCount[$tick] -ne 9) { throw "$Case expected nine frame records at $tick" }
        foreach($key in @("$tick/frame/4294967295/0", "$tick/dispatch/$($Cue.prepare.instruction)/$($Cue.prepare.shader)",
                         "$tick/dispatch/$($Cue.primary.instruction)/$($Cue.primary.shader)")) {
            if(-not $groups.ContainsKey($key) -or $groups[$key].Count -ne 7) { throw "$Case missing whole frame, primary or prepare at $tick" }
        }
    }
    $rows=foreach($key in $groups.Keys) {
        $p=$key.Split('/')
        $v=@($groups[$key] | Sort-Object)
        if($v.Count -ne 7) { throw "$Case incomplete GPU stage $key" }
        [pscustomobject]@{kind='pre_height_gpu_ms';case=$Case;tick=[long]$p[0];stage=$p[1];
            instruction=[long]$p[2];shader=[int]$p[3];count=$v.Count;median_ms=$v[3];min_ms=$v[0];max_ms=$v[6]}
    }
    $rows=@($rows | Sort-Object tick,@{Expression={$_.median_ms};Descending=$true})
    foreach($row in $rows) { $summary.Add($row) }
    return $rows
}
function Add-PreHeightParity([string[]]$Baseline,[string[]]$Candidate,[string]$Key,$Cue) {
    $seq=@($Cue.sequence)
    if($seq.Count -ne 7 -or $seq[2] -ne $Cue.slow -or $seq[3] -ne $Cue.other -or $seq[6] -ne $seq[2]) {
        throw "$Key malformed parity input list"
    }
    $a=@($Baseline -cmatch '^NW21_PRE_HEIGHT_HASH=')
    $b=@($Candidate -cmatch '^NW21_PRE_HEIGHT_HASH=')
    if($a.Count -ne 7 -or $b.Count -ne 7) { throw "$Key incomplete parity sequence" }
    $ok=$true
    for($i=0;$i -lt 7;$i++) {
        $pattern="^NW21_PRE_HEIGHT_HASH=index:${i} tick:$($seq[$i]) rgba8_sha256:([a-f0-9]{64})$"
        $x=[regex]::Match($a[$i],$pattern)
        $y=[regex]::Match($b[$i],$pattern)
        if(-not $x.Success -or -not $y.Success) { throw "$Key invalid parity row $i" }
        $same=$x.Groups[1].Value -ceq $y.Groups[1].Value
        $ok=$ok -and $same
        $summary.Add([ordered]@{kind='pre_height_parity';cue=$Key;index=$i;tick=$seq[$i];
            baseline=$x.Groups[1].Value;candidate=$y.Groups[1].Value;equal=$same})
    }
    return ($ok -and $a[2].Split(' ')[2] -ceq $a[6].Split(' ')[2] -and $b[2].Split(' ')[2] -ceq $b[6].Split(' ')[2])
}
function Invoke-PreHeight {
    if($PresentMon -or $KeepFullFrames) { throw 'This focused bundle needs neither PresentMon nor frame dumps' }
    if($receipt.height_probe.ordinary_package_sha256 -cne $receipt.profiles.'2160p'.production_nwp_sha256) {
        throw 'The baseline does not match the ordinarily played UHD package'
    }
    foreach($key in @('pre-c','pre-f')) {
        $cue=$receipt.height_probe.cues.$key
        $baseline='pre-height-baseline'
        $candidate="$key-cache"
        # Measure ordinary GPU first. The earlier app cadence is not proof
        # that the primary dominates either cue.
        $case="$key-A1-ordinary"
        $lines=Invoke-Cube 2160 $case @('--profile-pre-height',$key,$baseline)
        $rows=@(Add-PreHeightTimings $lines $case $cue)
        $slow=@($rows | Where-Object { $_.tick -eq $cue.slow })
        $frame=@($slow | Where-Object { $_.stage -eq 'frame' })[0]
        $top=@($slow | Where-Object { $_.stage -eq 'dispatch' })[0]
        $share=$top.median_ms/$frame.median_ms
        $useCache=$top.shader -eq $cue.primary.shader -and $top.instruction -eq $cue.primary.instruction -and $share -ge 0.5
        $summary.Add([ordered]@{kind='pre_height_dominance';cue=$key;tick=$cue.slow;top_shader=$top.shader;
            top_instruction=$top.instruction;share_of_frame_medians=$share;run_cache=$useCache})
        if(-not $useCache) { continue }
        $a=Invoke-Cube 2160 "$key-parity-ordinary" @('--verify-pre-height-parity',$key,$baseline)
        $b=Invoke-Cube 2160 "$key-parity-cache" @('--verify-pre-height-parity',$key,$candidate)
        if(-not (Add-PreHeightParity $a $b $key $cue)) {
            $summary.Add([ordered]@{kind='pre_height_cache_not_timed';cue=$key;reason='full-frame or re-entry parity mismatch'})
            continue
        }
        foreach($label in @('B1-cache','B2-cache','A2-ordinary')) {
            $arm=if($label.StartsWith('A')) { $baseline } else { $candidate }
            $case="$key-$label"
            $lines=Invoke-Cube 2160 $case @('--profile-pre-height',$key,$arm)
            $null=Add-PreHeightTimings $lines $case $cue
        }
    }
}
function Add-PostSplitTimings([string[]]$Lines,[string]$Case,$Cue,[bool]$Split,[bool]$Publish=$true) {
    $tick=[long]$Cue.tick
    $inst=[long]$Cue.primary.instruction
    $shader=[int]$Cue.primary.shader
    $display=[long]$Cue.present
    $stages=[System.Collections.Generic.List[string]]::new()
    $stages.Add('frame/4294967295/0')
    $previous=-1L;$found=$false
    foreach($dispatch in @($Cue.dispatches)) {
        $di=[long]$dispatch.instruction;$si=[int]$dispatch.shader
        if($di -le $previous -or $si -le 0 -or $di -ge $display) { throw "$Case invalid dispatch inventory" }
        $previous=$di
        if($di -eq $inst -and $si -eq $shader) {
            $found=$true
            if($Split) {
                $stages.Add("post_trace/$inst/$shader")
                $stages.Add("post_handoff/$inst/0")
                $stages.Add("post_shade/$inst/1")
                continue
            }
        }
        $stages.Add("dispatch/$di/$si")
    }
    if(-not $found -or $stages.Count -lt 3) { throw "$Case incomplete dispatch inventory" }
    $stages.Add("display_dispatch/$display/0")
    $stages.Add("display_copy/$display/0")
    $samples=@($Lines -cmatch '^NW21_WARM_SAMPLE=')
    $gpu=@($Lines -cmatch '^NW_GPU_STAGE_V1=')
    if($samples.Count -ne 9 -or $gpu.Count -ne 9*$stages.Count) { throw "$Case incomplete warm frames or timestamp inventory" }
    $all=@{};$frameId=-1L
    [decimal]$frequency=0;[decimal]$previousFrameEnd=0
    for($sample=0;$sample -lt 9;$sample++) {
        $measured=[int]($sample -ge 2)
        if($samples[$sample] -cne "NW21_WARM_SAMPLE=tick:$tick index:$sample measured:$measured") {
            throw "$Case incorrect warm sample order or retained range"
        }
        [decimal]$frameEnd=0;[decimal]$previousEnd=0
        for($i=0;$i -lt $stages.Count;$i++) {
            $line=$gpu[$sample*$stages.Count+$i]
            if($line -cnotmatch '^NW_GPU_STAGE_V1=(\d+),(\d+),([a-z_]+),(\d+),(\d+),(\d+),(\d+),(\d+),(\d+)$') {
                throw "$Case malformed GPU timestamp"
            }
            $frame=[long]$Matches[1];$key="$($Matches[3])/$($Matches[4])/$($Matches[5])"
            $begin=[decimal]$Matches[7];$end=[decimal]$Matches[8];$rate=[decimal]$Matches[9]
            if([long]$Matches[2] -ne $tick -or [long]$Matches[6] -ne $tick -or
               $key -cne $stages[$i] -or $end -lt $begin -or $rate -le 0 -or
               ($frequency -ne 0 -and $frequency -ne $rate)) { throw "$Case invalid GPU timestamp or stage order" }
            $frequency=$rate
            if($i -eq 0) {
                if(($sample -gt 0 -and $frame -ne $frameId+1) -or $end -eq $begin -or
                   $begin -lt $previousFrameEnd) { throw "$Case invalid whole-frame interval" }
                $frameId=$frame;$frameEnd=$end;$previousEnd=$begin;$previousFrameEnd=$end
            } else {
                if($frame -ne $frameId -or $begin -lt $previousEnd -or $end -gt $frameEnd) {
                    throw "$Case unbound or overlapping measure"
                }
                $previousEnd=$end
            }
            if($measured) {
                if(-not $all.ContainsKey($key)) { $all[$key]=[System.Collections.Generic.List[double]]::new() }
                $all[$key].Add(1000.0*[double]($end-$begin)/[double]$rate)
            }
        }
    }
    $rows=foreach($key in $stages) {
        $fields=$key.Split('/')
        $v=@($all[$key] | Sort-Object)
        if($v.Count -ne 7) { throw "$Case incomplete retained GPU stage $key" }
        [pscustomobject]@{kind='post_split_gpu_ms';case=$Case;tick=$tick;stage=$fields[0];
            instruction=[long]$fields[1];shader=[int]$fields[2];count=$v.Count;
            median_ms=$v[3];min_ms=$v[0];max_ms=$v[6]}
    }
    if($Publish) { foreach($row in $rows) { $summary.Add($row) } }
    return $rows
}
function Add-PostSplitParity([string[]]$Baseline,[string[]]$Candidate,[string]$Key,$Cue,[bool]$Row=$false) {
    $seq=@($Cue.sequence)
    if($seq.Count -ne 6 -or $seq[2] -ne $Cue.tick -or $seq[5] -ne $Cue.tick -or
       $seq[0]+1 -ne $seq[1] -or $seq[3]+1 -ne $seq[4] -or
       $seq[1] -ge $Cue.tick -or $Cue.tick -ge $seq[3]) { throw "$Key invalid parity window" }
    $prefix=if($Row) { 'NW21_POST_AB_ROW_HASH' } else { 'NW21_POST_SPLIT_HASH' }
    $a=@($Baseline -cmatch ('^'+$prefix+'='))
    $b=@($Candidate -cmatch ('^'+$prefix+'='))
    if($a.Count -ne 6 -or $b.Count -ne 6) { throw "$Key incomplete full-frame parity sequence" }
    $same=$true;$firstA='';$firstB=''
    $distinctAB=[System.Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    for($i=0;$i -lt 6;$i++) {
        $pattern="^${prefix}=index:$i tick:$($seq[$i]) rgba8_sha256:([a-f0-9]{64})$"
        $x=[regex]::Match($a[$i],$pattern)
        $y=[regex]::Match($b[$i],$pattern)
        if(-not $x.Success -or -not $y.Success) { throw "$Key invalid full-frame parity row $i" }
        $before=$x.Groups[1].Value;$after=$y.Groups[1].Value
        if($i -eq 2) { $firstA=$before;$firstB=$after }
        $equal=$before -ceq $after
        $reentrySame=$i -ne 5 -or ($before -ceq $firstA -and $after -ceq $firstB)
        $same=$same -and $equal -and $reentrySame
        if($Row) {
            if($i -ge 1 -and $i -le 3) { $null=$distinctAB.Add($before) }
            $summary.Add([ordered]@{kind='post_ab_row_parity';cue=$Key;index=$i;tick=$seq[$i];
                ordinary=$before;row=$after;equal=$equal;reentry_exact=$reentrySame})
        } else {
            $summary.Add([ordered]@{kind='post_split_parity';cue=$Key;index=$i;tick=$seq[$i];
                ordinary=$before;split=$after;equal=$equal})
        }
    }
    if($Row -and $distinctAB.Count -lt 2) { throw "$Key parity is vacuous within the AB cue" }
    return $same
}
function Assert-PostSplitWitnessIdentity([string[]]$Lines,[string]$Key,$Cue,[string]$Package,$Gpu) {
    $mode="$Key-split"
    $variant=@($Lines -cmatch '^NW21_DIAGNOSTIC_VARIANT=')
    $base="NW21_DIAGNOSTIC_VARIANT=post-baseline baseline_package_sha256:$Package modified_shaders:0"
    $split="NW21_DIAGNOSTIC_VARIANT=$mode baseline_package_sha256:$Package modified_shaders:2"
    $expected=@($Cue.variants.PSObject.Properties | Where-Object { $_.Name -clike "${mode}:*" })
    if($variant.Count -ne 2 -or @($variant -ceq $base).Count -ne 1 -or @($variant -ceq $split).Count -ne 1 -or
       $expected.Count -ne 2 -or @($Lines -cmatch '^NW21_SHADER_DELTA=').Count -ne 2) {
        throw "$Key paired witness has an unbound package or variant"
    }
    foreach($record in $expected) {
        $slot=$record.Name.Split(':')[1]
        if($slot -cnotin @('1',[string]$Cue.primary.shader)) { throw "$Key paired witness has an unexpected shader" }
        $delta="NW21_SHADER_DELTA=id:$slot from:$($record.Value.ordinary) to:$($record.Value.replacement)"
        if(@($Lines -ceq $delta).Count -ne 1) { throw "$Key paired witness has a stale or incorrect DXIL identity" }
    }
    $adapters=@($Lines -cmatch '^NW21_POST_STAGE_ADAPTER=')
    if($adapters.Count -ne 2) { throw "$Key paired witness is missing hardware adapter receipts" }
    foreach($arm in @('post-baseline',$mode)) {
        $expectedAdapter="NW21_POST_STAGE_ADAPTER=mode:$arm vendor:$($Gpu.vendor) device:$($Gpu.device) driver:$($Gpu.driver) software:0"
        if(@($adapters -ceq $expectedAdapter).Count -ne 1) { throw "$Key paired witness adapter or driver mismatch" }
    }
}
function Add-PostSplitWitness([string[]]$Lines,[string]$Key,$Cue,[string]$Scope) {
    $pos=[long]$Cue.present
    $steps=if($Scope -ceq 'raw') { @($Cue.witness_stages) } else {
        @([pscustomobject]@{stage='display_rgba8';instruction=$pos;banks=@(
            [pscustomobject]@{key='display';width=3840;height=2160;components=@('r','g','b','a')})})
    }
    $steps=@($steps)
    $stepCount=if($Scope -ceq 'display') { 1 } elseif($Key -ceq 'post-aa') { 20 } else { 13 }
    if($steps.Count -ne $stepCount -or ($Scope -ceq 'raw' -and
       ($steps[0].stage -cne 'primary' -or $steps[0].instruction -ne $Cue.primary.instruction -or
        $steps[-1].instruction -ge $pos))) { throw "$Key invalid $Scope witness stage inventory" }
    $rows=@($Lines -cmatch '^NW21_POST_STAGE_RESULT=')
    $pattern='^NW21_POST_STAGE_RESULT=cue:'+$Key+' tick:'+$Cue.tick+' scope:'+$Scope+' stage:([a-z][a-z0-9_]*) instruction:(\d+) passed:(\d+) exact:([01])$'
    if($rows.Count -ne 1 -or $rows[0] -cnotmatch $pattern) { throw "$Key invalid $Scope witness result" }
    $stage=$Matches[1];$instruction=[long]$Matches[2];$passed=[int]$Matches[3];$exact=$Matches[4] -ceq '1'
    $checks=@($Lines -cmatch '^NW21_POST_STAGE_CHECK=')
    $componentRows=@($Lines -cmatch '^NW21_POST_STAGE_COMPONENT=')
    if($Scope -ceq 'raw' -and $exact) {
        if($stage -cne 'raw_ladder_exact' -or $instruction -ne $steps[-1].instruction -or
           $passed -ne $steps.Count -or $checks.Count -ne $steps.Count -or $componentRows.Count -ne 0) {
            throw "$Key raw witness reported equality without completing the stage ladder"
        }
        $current=$null
    } else {
        if($passed -ge $steps.Count -or $checks.Count -ne $passed+1) {
            throw "$Key invalid first unequal stage position in $Scope witness"
        }
        $current=$steps[$passed]
        if($stage -cne $current.stage -or $instruction -ne $current.instruction) {
            throw "$Key $Scope witness first stage is not the announced stage"
        }
    }
    $previous=-1
    for($i=0;$i -lt $checks.Count;$i++) {
        $step=$steps[$i]
        $exactBit=[int]($exact -or $i -lt $passed)
        $wanted="NW21_POST_STAGE_CHECK=stage:$($step.stage) instruction:$($step.instruction) exact:$exactBit"
        if($step.instruction -le $previous -or $checks[$i] -cne $wanted) { throw "$Key incorrect $Scope stage check order" }
        $previous=$step.instruction
    }
    if($Scope -ceq 'display' -and $exact) {
        if($componentRows.Count -ne 0) { throw "$Key exact display witness unexpectedly emitted mismatch components" }
        $current=$null
    }
    $channels=[System.Collections.Generic.List[object]]::new()
    $anyDifference=$false
    if($current) {
        $needed=@{}
        foreach($bank in @($current.banks)) {
            if($bank.width -lt 1 -or $bank.width -gt 3840 -or $bank.height -lt 1 -or $bank.height -gt 2160) {
                throw "$Key invalid $Scope bank geometry"
            }
            foreach($channel in @($bank.components)) {
                $componentKey="$($bank.key)/$channel"
                if($needed.ContainsKey($componentKey)) { throw "$Key ambiguous $Scope component inventory" }
                $needed[$componentKey]=$bank
            }
        }
        if($needed.Count -lt 1 -or $componentRows.Count -ne $needed.Count) { throw "$Key incomplete $Scope mismatch component inventory" }
        foreach($record in $componentRows) {
            if($record -cnotmatch '^NW21_POST_STAGE_COMPONENT=bank:([a-z][a-z0-9_]*) component:([a-z][a-z0-9_]*) count:(\d+) nonfinite:(\d+) x:(-?\d+) y:(-?\d+) ordinary:([a-f0-9]{8}) split:([a-f0-9]{8}) max_ulp:(\d+)$') {
                throw "$Key malformed $Scope witness component"
            }
            $bankKey=$Matches[1];$channel=$Matches[2];$n=[long]$Matches[3];$nonfinite=[long]$Matches[4]
            $x=[int]$Matches[5];$y=[int]$Matches[6];$ordinary=$Matches[7];$split=$Matches[8];$ulp=[long]$Matches[9]
            $componentKey="$bankKey/$channel"
            if(-not $needed.ContainsKey($componentKey)) { throw "$Key unknown or repeated $Scope witness component" }
            $bank=$needed[$componentKey]
            $needed.Remove($componentKey)
            $pixels=[long]$bank.width*$bank.height
            if($n -gt $pixels -or $nonfinite -gt $pixels -or $ulp -gt 4294967295 -or
               ($n -eq 0 -and ($x -ne -1 -or $y -ne -1 -or $ordinary -cne '00000000' -or $split -cne '00000000' -or $ulp -ne 0)) -or
               ($n -ne 0 -and ($x -lt 0 -or $y -lt 0 -or $x -ge $bank.width -or $y -ge $bank.height -or $ordinary -ceq $split))) {
                throw "$Key invalid $Scope witness counts, coordinates or words"
            }
            if($Scope -ceq 'display' -and ($nonfinite -ne 0 -or $ordinary -cnotmatch '^000000[0-9a-f]{2}$' -or
                                            $split -cnotmatch '^000000[0-9a-f]{2}$' -or $ulp -gt 255)) {
                throw "$Key display witness must report byte channels"
            }
            $anyDifference=$anyDifference -or $n -ne 0
            $channels.Add([ordered]@{kind='post_split_witness_component';cue=$Key;tick=$Cue.tick;scope=$Scope;
                stage=$stage;instruction=$instruction;bank=$bankKey;component=$channel;count=$n;nonfinite=$nonfinite;
                x=$x;y=$y;ordinary_bits=$ordinary;split_bits=$split;max_ulp=$ulp})
        }
        if($exact -eq $anyDifference) { throw "$Key $Scope result and component differences disagree" }
    }
    foreach($channel in $channels) { $summary.Add($channel) }
    $summary.Add([ordered]@{kind='post_split_witness';cue=$Key;tick=$Cue.tick;scope=$Scope;
        stage=$stage;instruction=$instruction;preceding_exact=$passed;exact=$exact})
    return $exact
}
function Add-PostSplitStageWitness([string]$Key,$Cue) {
    $package=$receipt.profiles.'2160p'.production_nwp_sha256
    $gpu=$receipt.previous_ordinary.gpu
    $raw=Invoke-Cube 2160 "$Key-raw-witness" @('--probe-post-split-stages',$Key,'--hardware') $false $false
    Assert-PostSplitWitnessIdentity $raw $Key $Cue $package $gpu
    if(Add-PostSplitWitness $raw $Key $Cue 'raw') {
        $display=Invoke-Cube 2160 "$Key-display-witness" @('--compare-post-split-display',$Key) $false $false
        Assert-PostSplitWitnessIdentity $display $Key $Cue $package $gpu
        $geometry='^NW21_NATIVE=tick:'+$Cue.tick+' render:3840x2160 output_rgba32f_bytes:132710400 display:3840x2160 backbuffer:3840x2160 buffer_count:\d+ dxgi_source:3840x2160 client:3840x2160 .* monitor_contains_client:1 native_extent:1 presented:[1-9]\d* package_sha256:'+$package+'$'
        if(@($display -cmatch '^NW21_NATIVE=').Count -ne 2 -or @($display -cmatch $geometry).Count -ne 2) {
            throw "$Key paired display witness lacks both native UHD presentations at the admitted tick"
        }
        if(Add-PostSplitWitness $display $Key $Cue 'display') {
            $summary.Add([ordered]@{kind='post_split_not_localized_at_selected_tick';cue=$Key;tick=$Cue.tick;
                reason='selected raw and paired display readbacks match despite a six-frame or re-entry parity failure; no phase timing'})
        }
    }
}
function Get-PostTapSpec([string]$Key) {
    $spare='adc0339d4b74201a5d8aa6a814a67969a951622167b01bec433de815aa931588'
    switch -CaseSensitive ($Key) {
        'post-aa' { return @{primary=148;fused='945e0129bcb745ff2741928edca6198b24fdd3809114dd05e3d2b980b5064223';spare=$spare;
            trace='43a4610cdfdb3cba9979033925ed8209097914f8edcf9112219b9cb8f12cdbb6';
            shade='97824525e6d2151df1f8e7c3b9f32e062db4b612608a6b7783ffac2a1d83c031';
            pixels=@(@{x=14;y=0;channel=0;old_fused='3ea10769';old_split='3ea1076a'})} }
        'post-ab' { return @{primary=169;fused='91ae516a0ce67441837192810fd970711f6cf704a8194d3957da7b4c94b32264';spare=$spare;
            trace='d68a36dca6d7f0b079d5836cfa3ea3a4c00e6bdf658208b19b79091f4a3d5f54';
            shade='de29680e0d637f0e332ae56c79ec1572a2a0d0982f6e62905f3e71f63b0edfeb';
            pixels=@(@{x=1251;y=133;channel=4;old_fused='beb51c2a';old_split='3f6c2739'},
                     @{x=8;y=2;channel=3;old_fused='409484c8';old_split='409484c7'})} }
        default { throw 'Unknown primary tap cue' }
    }
}
function Get-PostTapFieldNames {
    ('magic,version,role,sample,pixel_x,pixel_y,hit,tier,object_id,tint,tag,depth,hit_distance,projection,'+
     'position_x,position_y,position_z,normal_x,normal_y,normal_z,ray_x,ray_y,ray_z,eye_x,eye_y,eye_z,'+
     'right_x,right_y,right_z,up_x,up_y,up_z,forward_x,forward_y,forward_z,branch,material_r,effective_base_r,'+
     'light_delta_x,light_delta_y,light_delta_z,light_distance,attenuation,toward_x,toward_y,toward_z,cosine,'+
     'diffuse_amount,rim_amount,back_amount,diffuse_r,rim_r,back_r,lobe_r,attenuated_lobe_r,response_r,fog_input_r,'+
     'fog_delta_x,fog_delta_y,fog_delta_z,fog_distance,fog_q,fog_amount,fog_keep,fog_kept_r,fog_before_clamp_r,final_r').Split(',')
}
function Assert-PostTapManifest([string]$Key,$Cue,$Spec) {
    $tap=$Cue.tap
    if($tap.source_head -cne '3cd74b433ba136e137260b60649f6c52b2f7b3b9' -or
       [long]$tap.source_artifact_id -ne 15788088876 -or $tap.tap_buffer -ne 7 -or
       $tap.begin -ne 132710768 -or $tap.stride -ne 384 -or $tap.words -ne 96 -or
       $tap.end -ne $tap.begin+3*$tap.stride*$Spec.pixels.Count -or $tap.magic -cne '4e573231' -or $tap.abi -ne 1 -or
       ($tap.roles -join ',') -cne 'fused,producer,consumer' -or
       ($tap.fields -join ',') -cne ((Get-PostTapFieldNames) -join ',') -or
       ($tap.consumer_reconstruction -join ',') -cne 'ray,projection' -or
       ($tap.unrepresented_consumer_inputs -join ',') -cne 'hit_distance' -or
       @($tap.pinned_split.PSObject.Properties).Count -ne 2 -or
       $tap.pinned_split.'1' -cne $Spec.shade -or $tap.pinned_split.([string]$Spec.primary) -cne $Spec.trace -or
       $tap.witnesses.Count -ne $Spec.pixels.Count) {
        throw "$Key build receipt does not bind the pinned primary tap layout"
    }
    $channelNames=@('r','g','b','depth','nx','ny','nz')
    for($i=0;$i -lt $Spec.pixels.Count;$i++) {
        $expect=$Spec.pixels[$i]
        $actual=$tap.witnesses[$i]
        if($actual.x -ne $expect.x -or $actual.y -ne $expect.y -or
           $actual.component -cne $channelNames[$expect.channel] -or
           $actual.ordinary -cne $expect.old_fused -or $actual.split -cne $expect.old_split) {
            throw "$Key primary tap witness metadata differs from Diagnostics 10"
        }
    }
}
function Get-PostTapVariantRows([string]$Key,$Cue,$Spec,[string]$Package,[string]$Mode) {
    $slots=switch -CaseSensitive ($Mode) {
        'post-baseline' { }
        "$Key-split" { $Spec.primary; 1 }
        "$Key-fused-tap" { $Spec.primary }
        "$Key-split-tap" { $Spec.primary; 1 }
        "$Key-fused-arith" { if($Key -cne 'post-aa') { throw 'Arithmetic taps are AA-only' }; $Spec.primary }
        "$Key-split-arith" { if($Key -cne 'post-aa') { throw 'Arithmetic taps are AA-only' }; 1 }
        default { throw "$Key unexpected tap mode $Mode" }
    }
    $slots=@($slots | Where-Object { $null -ne $_ })
    $variants=@($Cue.variants.PSObject.Properties | Where-Object Name -CLike "${Mode}:*")
    if($variants.Count -ne $slots.Count) { throw "$Key tap mode $Mode has an incorrect DXIL inventory" }
    foreach($slot in $slots) {
        $property=$Cue.variants.PSObject.Properties["${Mode}:$slot"]
        if($null -eq $property) { throw "$Key tap mode $Mode lacks DXIL slot $slot" }
        $d=$property.Value
        $original=if($slot -eq 1) { $Spec.spare } else { $Spec.fused }
        if($d.ordinary -cne $original -or $d.replacement -cnotmatch '^[a-f0-9]{64}$' -or $d.replacement -ceq $original) {
            throw "$Key tap mode $Mode has a stale DXIL identity"
        }
        if($Mode -ceq "$Key-split") {
            $pinned=if($slot -eq 1) { $Spec.shade } else { $Spec.trace }
            if($d.replacement -cne $pinned) { throw "$Key old split DXIL changed" }
        }
        "NW21_SHADER_DELTA=id:$slot from:$original to:$($d.replacement)"
    }
    "NW21_DIAGNOSTIC_VARIANT=$Mode baseline_package_sha256:$Package modified_shaders:$($slots.Count)"
}
function Assert-PostTapIdentity([string[]]$Lines,[string]$Key,$Cue,$Spec,[string]$Package,[string[]]$Modes) {
    $wanted=@(foreach($mode in $Modes) { Get-PostTapVariantRows $Key $Cue $Spec $Package $mode })
    $actual=@($Lines -cmatch '^NW21_(DIAGNOSTIC_VARIANT|SHADER_DELTA)=')
    # Native prints each mode's deltas before its variant header; bind the
    # exact inventory as a group without depending on order within the mode.
    $at=0
    $seen=[System.Collections.Generic.List[string]]::new()
    foreach($line in $actual) {
        $seen.Add($line)
        if($line.StartsWith('NW21_DIAGNOSTIC_VARIANT=')) {
            if($at -ge $Modes.Count) { throw "$Key repeated tap variant receipt" }
            $group=@(Get-PostTapVariantRows $Key $Cue $Spec $Package $Modes[$at])
            if((@($seen | Sort-Object) -join ',') -cne (($group | Sort-Object) -join ',')) {
                throw "$Key unbound or stale tap variant/DXIL receipt"
            }
            $seen.Clear()
            $at++
        }
    }
    if($seen.Count -ne 0 -or $at -ne $Modes.Count -or $actual.Count -ne $wanted.Count) {
        throw "$Key missing or trailing tap shader evidence"
    }
}
function Add-PostTapWitness([string[]]$Lines,[string]$Key,$Cue,[string]$Package) {
    $spec=Get-PostTapSpec $Key
    $adapter=@($Lines -cmatch '^NW21_POST_TAP_ADAPTER=')
    if($adapter.Count -ne 1 -or $adapter[0] -cne 'NW21_POST_TAP_ADAPTER=scope:hardware vendor:10DE device:2C05 driver:32.0.16.1088') {
        throw "$Key tap witness must use the recorded RTX adapter and driver"
    }
    $results=@($Lines -cmatch '^NW21_POST_TAP_RESULT=')
    $resultPattern='^NW21_POST_TAP_RESULT=cue:'+$Key+' tick:'+$Cue.tick+' scope:hardware original_witness:(matched|not_reproduced) inputs:(accepted|refused) arithmetic:(accepted|refused|not_applicable)$'
    if($results.Count -ne 1 -or $results[0] -cnotmatch $resultPattern) { throw "$Key missing or invalid tap result" }
    $original=$Matches[1];$inputs=$Matches[2];$arithmetic=$Matches[3]
    $gates=@($Lines -cmatch '^NW21_POST_TAP_GATE=')
    $reasons=@{}
    $statuses=@{inputs=$inputs;arithmetic=$arithmetic}
    foreach($gate in $gates) {
        if($gate -cnotmatch '^NW21_POST_TAP_GATE=tier:(inputs|arithmetic) status:(accepted|refused|not_applicable) reason:([a-z_]+)$') {
            throw "$Key malformed primary tap gate"
        }
        $tier=$Matches[1];$status=$Matches[2];$reason=$Matches[3]
        if($reasons.ContainsKey($tier) -or $statuses[$tier] -cne $status -or
           ($status -ceq 'accepted' -and $reason -cne 'qualified') -or
           ($status -ceq 'refused' -and $reason -cnotin @('original_witness_mismatch','output_observer_effect','packet_observer_effect','producer_record_changed','invalid_record')) -or
           ($status -ceq 'not_applicable' -and $reason -cnotin @('input_disagreement','not_aa','inputs_refused'))) {
            throw "$Key inconsistent primary tap gate"
        }
        $reasons[$tier]=$reason
    }
    if($gates.Count -ne 2 -or
       ($original -ceq 'not_reproduced' -and ($inputs -cne 'refused' -or $reasons.inputs -cne 'original_witness_mismatch')) -or
       ($original -ceq 'matched' -and $reasons.inputs -ceq 'original_witness_mismatch') -or
       ($arithmetic -cne 'not_applicable' -and ($Key -cne 'post-aa' -or $inputs -cne 'accepted'))) {
        throw "$Key primary tap tiers contradict the original-witness gate"
    }
    $modes=@('post-baseline',"$Key-split")
    if($original -ceq 'matched') { $modes+=@("$Key-fused-tap","$Key-split-tap") }
    if($arithmetic -cne 'not_applicable') { $modes+=@("$Key-fused-arith","$Key-split-arith") }
    Assert-PostTapIdentity $Lines $Key $Cue $spec $Package $modes
    $pending=[System.Collections.Generic.List[object]]::new()
    $witnessRows=@($Lines -cmatch '^NW21_POST_TAP_WITNESS=')
    $replays=@($Lines -cmatch '^NW21_POST_TAP_REPLAY=')
    $packets=@($Lines -cmatch '^NW21_POST_TAP_PACKET=')
    $records=@($Lines -cmatch '^NW21_POST_TAP_RECORD=')
    $count=$spec.pixels.Count
    $words='[a-f0-9]{8}(?:,[a-f0-9]{8}){6}'
    $hasInputReplay=$original -ceq 'matched'
    $hasArithmeticReplay=$arithmetic -cne 'not_applicable'
    $trustedInputs=$inputs -ceq 'accepted'
    $trustedArithmetic=$arithmetic -ceq 'accepted'
    if($witnessRows.Count -ne $count -or
       $replays.Count -ne $count*([int]$hasInputReplay+[int]$hasArithmeticReplay) -or
       $packets.Count -ne $count*[int]$trustedInputs -or
       $records.Count -ne $count*(3*[int]$trustedInputs+2*[int]$trustedArithmetic)) {
        throw "$Key incomplete tap evidence or raw records from an unqualified tier"
    }
    $allOriginal=$true
    $allReplay=@{inputs=$true;arithmetic=$true}
    $roleIds=@{fused=0;producer=1;consumer=2}
    for($i=0;$i -lt $count;$i++) {
        $site=$spec.pixels[$i]
        $xy="x:$($site.x) y:$($site.y)"
        $pair=" fused:($words) split:($words)$"
        $wanted='^NW21_POST_TAP_WITNESS=cue:'+$Key+' tick:'+$Cue.tick+' '+$xy+$pair
        if($witnessRows[$i] -cnotmatch $wanted) { throw "$Key missing or out-of-order original tap pixel" }
        $fused=$Matches[1];$split=$Matches[2]
        $allOriginal=$allOriginal -and ($fused.Split(',')[$site.channel] -ceq $site.old_fused -and
                                        $split.Split(',')[$site.channel] -ceq $site.old_split)
        $pending.Add([ordered]@{kind='post_tap_reference';cue=$Key;tick=$Cue.tick;x=$site.x;y=$site.y;
            fused=$fused.Split(',');split=$split.Split(',')})
        foreach($tier in @('inputs','arithmetic')) {
            if(($tier -ceq 'inputs' -and -not $hasInputReplay) -or
               ($tier -ceq 'arithmetic' -and -not $hasArithmeticReplay)) { continue }
            $index=if($tier -ceq 'inputs') { $i } else { $count+$i }
            $pattern='^NW21_POST_TAP_REPLAY=tier:'+$tier+' '+$xy+$pair
            if($replays[$index] -cnotmatch $pattern) { throw "$Key missing or out-of-order tap replay pixel" }
            $same=$Matches[1] -ceq $fused -and $Matches[2] -ceq $split
            if($statuses[$tier] -ceq 'accepted' -and -not $same) {
                throw "$Key accepted tap changed the pinned seven-word primary output"
            }
            $allReplay[$tier]=$allReplay[$tier] -and $same
            $pending.Add([ordered]@{kind='post_tap_replay';cue=$Key;tick=$Cue.tick;tier=$tier;x=$site.x;y=$site.y;
                exact=$same;fused=$Matches[1].Split(',');split=$Matches[2].Split(',')})
        }
        if($trustedInputs) {
            if($packets[$i] -cnotmatch ('^NW21_POST_TAP_PACKET='+$xy+' words:([a-f0-9]{8}(?:,[a-f0-9]{8}){7})$')) {
                throw "$Key missing or out-of-order independent producer packet"
            }
            $pending.Add([ordered]@{kind='post_tap_packet';cue=$Key;tick=$Cue.tick;x=$site.x;y=$site.y;
                words=$Matches[1].Split(',')})
        }
        foreach($tier in @('inputs','arithmetic')) {
            if($statuses[$tier] -cne 'accepted') { continue }
            $roles=if($tier -ceq 'inputs') { @('fused','producer','consumer') } else { @('fused','consumer') }
            $index=if($tier -ceq 'inputs') { $i*3 } else { $count*3+$i*2 }
            foreach($role in $roles) {
                $pattern='^NW21_POST_TAP_RECORD=tier:'+$tier+' '+$xy+' role:'+$role+' words:([a-f0-9]{8}(?:,[a-f0-9]{8}){95})$'
                if($records[$index++] -cnotmatch $pattern) { throw "$Key malformed or out-of-order trusted tap record" }
                $recordWords=$Matches[1].Split(',')
                $header=@('4e573231','00000001',('{0:x8}' -f $roleIds[$role]),('{0:x8}' -f $i),
                    ('{0:x8}' -f $site.x),('{0:x8}' -f $site.y),'00000001',('{0:x8}' -f [int]($tier -ceq 'arithmetic')))
                if(($recordWords[0..7] -join ',') -cne ($header -join ',')) {
                    throw "$Key stale GPU tap record header"
                }
                $pending.Add([ordered]@{kind='post_tap_record';cue=$Key;tick=$Cue.tick;tier=$tier;x=$site.x;y=$site.y;
                    role=$role;words=$recordWords})
            }
        }
    }
    if($allOriginal -ne ($original -ceq 'matched')) { throw "$Key result contradicts pinned original witness words" }
    foreach($tier in @('inputs','arithmetic')) {
        if($reasons[$tier] -ceq 'output_observer_effect' -and $allReplay[$tier]) {
            throw "$Key observer-effect refusal contradicts unchanged output words"
        }
    }
    foreach($row in $pending) { $summary.Add($row) }
    $summary.Add([ordered]@{kind='post_tap_result';cue=$Key;tick=$Cue.tick;original_witness=$original;
        inputs=$inputs;inputs_reason=$reasons.inputs;arithmetic=$arithmetic;arithmetic_reason=$reasons.arithmetic;
        witness_pixels=$count;unqualified_tap_records_omitted=$true})
}
function Invoke-PostTapWitness([string]$Key,$Cue) {
    $package=$receipt.profiles.'2160p'.production_nwp_sha256
    $lines=Invoke-Cube 2160 "$Key-primary-taps" @('--probe-post-primary-taps',$Key,'--hardware') $false $false
    Add-PostTapWitness $lines $Key $Cue $package
}
function Add-PostABPacketWitness([string[]]$Lines,$Cue,[string]$Package) {
    $key='post-ab'
    $spec=Get-PostTapSpec $key
    Assert-PostTapIdentity $Lines $key $Cue $spec $Package @('post-baseline','post-ab-split')
    $adapters=@($Lines -cmatch '^NW21_POST_PACKET_ADAPTER=')
    if($adapters.Count -ne 1 -or $adapters[0] -cnotmatch '^NW21_POST_PACKET_ADAPTER=scope:hardware vendor:[0-9A-F]{4} device:[0-9A-F]{4} driver:[^ ]+$') {
        throw 'AB packet witness has an invalid hardware adapter receipt'
    }
    $rightAdapter=$adapters[0] -ceq 'NW21_POST_PACKET_ADAPTER=scope:hardware vendor:10DE device:2C05 driver:32.0.16.1088'
    $last=@($Lines -cmatch '^NW21_POST_PACKET_RESULT=')
    if($last.Count -ne 1 -or $last[0] -cnotmatch '^NW21_POST_PACKET_RESULT=cue:post-ab tick:7273384 scope:hardware original_witness:(matched|not_reproduced) status:(accepted|refused) reason:(qualified|adapter_mismatch|original_witness_mismatch|split_control_changed|producer_packet_changed)$') {
        throw 'AB packet witness has an invalid result receipt'
    }
    $original=$Matches[1];$status=$Matches[2];$reason=$Matches[3]
    $witness=@($Lines -cmatch '^NW21_POST_PACKET_WITNESS=')
    if($witness.Count -ne 2) { throw 'AB packet witness did not report both original selected sites' }
    $word='[a-f0-9]{8}'
    $seven="($word(?:,$word){6})"
    $eight="($word(?:,$word){7})"
    $unchanged=$true
    $reproduced=$rightAdapter
    $observed=@()
    for($i=0;$i -lt $spec.pixels.Count;$i++) {
        $site=$spec.pixels[$i]
        $pattern='^NW21_POST_PACKET_WITNESS=x:'+$site.x+' y:'+$site.y+' fused:'+$seven+' split_before:'+$seven+' split_after:'+$seven+'$'
        if($witness[$i] -cnotmatch $pattern) { throw 'AB packet witness has an unbound native selected site' }
        $fused=$Matches[1].Split(',');$before=$Matches[2].Split(',');$after=$Matches[3].Split(',')
        $unchanged=$unchanged -and $Matches[2] -ceq $Matches[3]
        $reproduced=$reproduced -and $fused[$site.channel] -ceq $site.old_fused -and
            $before[$site.channel] -ceq $site.old_split -and $after[$site.channel] -ceq $site.old_split
        $observed+=@([ordered]@{kind='post_ab_packet_control';x=$site.x;y=$site.y;
            fused=$fused;split_before=$before;split_after=$after})
    }
    # A different adapter in another prefix/arm may refuse even when the
    # first adapter line and the visible selected words happen to agree.
    if($reason -cne 'adapter_mismatch' -and
       (($original -ceq 'matched') -ne $reproduced -or -not $rightAdapter)) {
        throw 'AB packet witness does not reproduce its reported original hardware controls'
    }
    $packets=@($Lines -cmatch '^NW21_POST_PACKET_BOUNDARY=')
    $depths=@($Lines -cmatch '^NW21_POST_PACKET_DEPTH=')
    $observations=@($Lines -cmatch '^NW21_POST_PACKET_')
    $ordered=@($adapters)+@($witness)+@($packets)+@($depths)+@($last)
    if(($observations -join "`n") -cne ($ordered -join "`n")) { throw 'AB packet receipt has unexpected marker order or fields' }
    if($status -ceq 'accepted') {
        if($reason -cne 'qualified' -or -not $rightAdapter -or -not $reproduced -or -not $unchanged -or
           $packets.Count -ne 1 -or $depths.Count -ne 1 -or
           $packets[0] -cnotmatch ('^NW21_POST_PACKET_BOUNDARY=x:8 y:2 first:'+$eight+' second:'+$eight+'$')) {
            throw 'AB packet acceptance lacks the exact uninstrumented controls and repeated boundary packet'
        }
        if($Matches[1] -cne $Matches[2]) { throw 'AB repeated producer packet was not bit-exact' }
        $packet=$Matches[1].Split(',')
        if($depths[0] -cnotmatch ('^NW21_POST_PACKET_DEPTH=x:8 y:2 before:('+$word+') repeat:('+$word+')$') -or
           $Matches[1] -cne $packet[3] -or $Matches[2] -cne $packet[3]) {
            throw 'AB stored depth does not match the repeated original packet'
        }
        $depth=$packet[3]
        $fusedDepth=$observed[1].fused[3];$splitDepth=$observed[1].split_before[3]
        $boundary=[ordered]@{kind='post_ab_packet_depth';cue=$key;tick=$Cue.tick;x=8;y=2;
            resource=2;byte_offset=123020;producer_shader=169;producer_depth=$depth;fused_depth=$fusedDepth;
            split_depth=$splitDepth;packet_words=$packet;
            matches_fused=($depth -ceq $fusedDepth);matches_split=($depth -ceq $splitDepth)}
    } else {
        if($reason -ceq 'qualified' -or $packets.Count -ne 0 -or $depths.Count -ne 0 -or
           ($reason -ceq 'original_witness_mismatch' -and ($reproduced -or -not $unchanged)) -or
           ($reason -ceq 'split_control_changed' -and $unchanged) -or
           ($reason -ceq 'producer_packet_changed' -and (-not $unchanged -or -not $reproduced))) {
            throw 'AB packet refusal contradicts its controls or contains unqualified boundary evidence'
        }
    }
    foreach($row in $observed) { $summary.Add($row) }
    if($status -ceq 'accepted') { $summary.Add($boundary) }
    $summary.Add([ordered]@{kind='post_ab_packet_result';cue=$key;tick=$Cue.tick;original_witness=$original;
        status=$status;reason=$reason;shader_edits=$false;phase_timings_collected=$false})
}
function Invoke-PostABPacket {
    if($PresentMon -or $KeepFullFrames) { throw 'This focused AB packet bundle uses neither PresentMon nor frame dumps' }
    $key='post-ab'
    $package=$receipt.profiles.'2160p'.production_nwp_sha256
    $cue=$receipt.post_probe.cues.$key
    $prior=$receipt.previous_ordinary
    $previous=$prior.cues.$key
    $gpu=$prior.gpu
    if($package -cne 'cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af' -or
       $receipt.post_probe.ordinary_package_sha256 -cne $package -or $prior.package_sha256 -cne $package -or
       $prior.head -cne '4647482c0603bcc59b5104fd304b7ca99f00f32e' -or [long]$prior.artifact_id -ne 15784927861 -or
       $gpu.vendor -cne '10DE' -or $gpu.device -cne '2C05' -or $gpu.driver -cne '32.0.16.1088' -or
       $cue.tick -ne 7273384 -or $cue.primary.instruction -ne 636 -or $cue.primary.shader -ne 169 -or $cue.spare_shader -ne 1 -or
       ($cue.sequence -join ',') -cne '7076586,7076587,7273384,7734874,7734875,7273384' -or
       $previous.tick -ne 7273384 -or $previous.primary_shader -ne 169 -or
       [decimal]$previous.frame_ms -ne [decimal]55.650144 -or [decimal]$previous.primary_ms -ne [decimal]51.426048 -or
       [decimal]$previous.share -ne [decimal]0.924) {
        throw 'AB packet bundle is not bound to the exact native cue and retained ordinary proof'
    }
    $spec=Get-PostTapSpec $key
    $w=$cue.packet_witness
    $normal=$w.normal_witness
    if($w.source_head -cne '0fcd741eeecc5a5010373a04d1e32d16c0c5409c' -or [long]$w.source_artifact_id -ne 15818238930 -or
       $w.tick -ne $cue.tick -or ($w.pixel -join ',') -cne '8,2' -or $w.resource -ne 2 -or $w.byte_offset -ne 123020 -or
       $w.producer_shader -ne $spec.primary -or $w.producer_dxil -cne $spec.trace -or
       $w.fused_depth -cne '409484c8' -or $w.split_depth -cne '409484c7' -or $normal.x -ne 1251 -or
       $normal.y -ne 133 -or $normal.component -cne 'nx' -or $normal.fused -cne 'beb51c2a' -or $normal.split -cne '3f6c2739') {
        throw 'AB packet witness is not bound to the exact Diagnostics 11 source and byte offset'
    }
    if(@($cue.variants.PSObject.Properties).Count -ne 2) { throw 'AB packet bundle must use only the original split DXIL' }
    $null=Get-PostTapVariantRows $key $cue $spec $package 'post-ab-split'
    $summary.Add([ordered]@{kind='post_split_prior_ordinary';cue=$key;tick=$cue.tick;instruction=636;shader=169;
        prior_head=$prior.head;artifact_id=$prior.artifact_id;source='https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7396089361';
        frame_median_ms=$previous.frame_ms;primary_median_ms=$previous.primary_ms;primary_share_percent=92.4;measured_in_this_run=$false})
    $a=Invoke-Cube 2160 'post-ab-parity-ordinary' @('--verify-post-split',$key,'post-baseline')
    $b=Invoke-Cube 2160 'post-ab-parity-split' @('--verify-post-split',$key,'post-ab-split')
    $parity=Add-PostSplitParity $a $b $key $cue
    $why=if($parity) { 'packet-only diagnostic' } else { 'full-frame or re-entry parity mismatch' }
    $summary.Add([ordered]@{kind='post_split_not_timed';cue=$key;reason=$why;full_display_and_reentry_parity=$parity})
    $lines=Invoke-Cube 2160 'post-ab-producer-packet' @('--probe-post-ab-packet','--hardware') $false $false
    Add-PostABPacketWitness $lines $cue $package
}
function Get-SixCaseSpec([string]$Key) {
    switch -CaseSensitive ($Key) {
        'pre-d'   { return @(5,2633149,3291436,2808896,282,71,344,22) }
        'pre-e'   { return @(6,3291436,3949723,3410332,357,92,419,22) }
        'break'   { return @(8,4608011,6418300,5563132,486,127,548,22) }
        'post-aa' { return @(9,6418300,7076587,6888904,561,148,623,22) }
        'post-ab' { return @(10,7076587,7734875,7273384,636,169,677,15) }
        'post-c'  { return @(11,7734875,8393162,7988581,690,183,731,15) }
        default   { throw 'Unexpected six-cue key' }
    }
}
function Assert-SixCase([string]$Key,$Cue) {
    $spec=@(Get-SixCaseSpec $Key)
    $seq=@(($spec[1]-1),$spec[1],$spec[3],($spec[2]-1),$spec[2],$spec[3])
    if($null -eq $Cue -or $Cue.index -ne $spec[0] -or $Cue.tick -ne $spec[3] -or
       ($Cue.sequence -join ',') -cne ($seq -join ',') -or
       $Cue.primary.instruction -ne $spec[4] -or $Cue.primary.shader -ne $spec[5] -or
       $Cue.present -ne $spec[6] -or @($Cue.dispatches).Count -ne $spec[7] -or
       $Cue.ordinary_sha256 -cnotmatch '^[a-f0-9]{64}$') {
        throw "$Key is not bound to the exact native cue and timing program"
    }
    foreach($op in $Cue.dispatches) {
        if($op.entry -cnotmatch '^(CSMain|Film[A-Za-z0-9]+)$') { throw "$Key unlabelled native dispatch" }
    }
    $candidates=@('pre-d','pre-e','post-aa','post-ab')
    switch -CaseSensitive ($Cue.action) {
        'compare' {
            $w=$Cue.warp
            if($Key -cnotin $candidates -or $Cue.mode -cne "six-$Key-stack" -or
               $Cue.variant.slot -ne $spec[5] -or $Cue.variant.ordinary -cne $Cue.ordinary_sha256 -or
               $Cue.variant.replacement -cnotmatch '^[a-f0-9]{64}$' -or $Cue.variant.replacement -ceq $Cue.ordinary_sha256 -or
               $w.tick -ne $Cue.tick -or $w.scope -cne 'native-WARP-primary' -or
               $w.exact -isnot [bool] -or -not $w.exact -or ($w.strip -join ',') -cne '3840,128' -or
               $w.ordinary_hits -le 0 -or $w.ordinary_hits -gt 491520 -or $w.ordinary_hits -ne $w.candidate_hits -or
               $w.driver -cnotmatch '^[^\s]+$' -or $w.image_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
               $w.normals_sha256 -cnotmatch '^[a-f0-9]{64}$') {
                throw "$Key lacks a bound shader replacement and qualified uninstrumented WARP receipt"
            }
        }
        'profile' {
            if($Key -cin @('post-aa','post-ab') -or $Cue.PSObject.Properties['variant'] -or
               $Cue.reason -cnotmatch '^(warp_[a-z0-9_]+|missing_stage_attribution_at_this_tick)$') {
                throw "$Key would repeat existing current stage evidence or ship an unqualified variant"
            }
        }
        'retained' {
            if($Key -cnotin @('post-aa','post-ab') -or $Cue.PSObject.Properties['variant'] -or
               $Cue.attribution.tick -ne $Cue.tick -or $Cue.attribution.source_comment -ne 7396100747 -or
               $Cue.attribution.primary_ms -le 0 -or $Cue.attribution.frame_ms -lt $Cue.attribution.primary_ms -or
               $Cue.reason -cnotmatch '^warp_[a-z0-9_]+$') {
                throw "$Key lacks matched previously retained stage evidence"
            }
        }
        default { throw "$Key has an unsupported six-cue disposition" }
    }
}
function Invoke-SixChild([string]$Case,[string]$Key,$Cue,[string]$Mode,[bool]$Parity) {
    $cmd=if($Parity) { '--verify-six-cue' } else { '--profile-six-cue' }
    $lines=Invoke-Cube 2160 $Case @($cmd,$Key,$Mode)
    $package=$receipt.profiles.'2160p'.production_nwp_sha256
    $candidate=$Mode -cne 'six-cue-baseline'
    if($candidate -and ($Cue.action -cne 'compare' -or $Mode -cne $Cue.mode)) { throw "$Case unbound candidate" }
    $n=[int]$candidate
    $wanted="NW21_DIAGNOSTIC_VARIANT=$Mode baseline_package_sha256:$package modified_shaders:$n"
    if(@($lines -cmatch '^NW21_DIAGNOSTIC_VARIANT=').Count -ne 1 -or @($lines -ceq $wanted).Count -ne 1 -or
       @($lines -cmatch '^NW21_SHADER_DELTA=').Count -ne $n) { throw "$Case incorrect exact ordinary or candidate binding" }
    if($candidate) {
        $v=$Cue.variant
        $delta="NW21_SHADER_DELTA=id:$($v.slot) from:$($v.ordinary) to:$($v.replacement)"
        if(@($lines -ceq $delta).Count -ne 1) { throw "$Case stale or incorrect shader identity" }
    }
    $first=if($Parity) { $Cue.sequence[0] } else { $Cue.tick }
    $geometry='^NW21_NATIVE=tick:'+$first+' render:3840x2160 output_rgba32f_bytes:132710400 display:3840x2160 backbuffer:3840x2160 buffer_count:\d+ dxgi_source:3840x2160 client:3840x2160 .* monitor_contains_client:1 native_extent:1 presented:[1-9]\d* package_sha256:'+$package+'$'
    if(@($lines -cmatch '^NW21_NATIVE=').Count -ne 1 -or @($lines -cmatch $geometry).Count -ne 1 -or
       @($lines -cmatch '^NW21_ADAPTER=').Count -ne 1 -or
       @($lines -cmatch '^NW21_ADAPTER=vendor:10DE device:2C05 name:".*" driver:32\.0\.16\.1088 software:0 ').Count -ne 1) {
        throw "$Case lacks exact, unclipped native RTX adapter and presentation"
    }
    return $lines
}
function Test-SixParity([string]$Key,$Cue,[string[]]$A,[string[]]$B) {
    $aRows=@($A -cmatch '^NW21_SIX_CUE_HASH=')
    $bRows=@($B -cmatch '^NW21_SIX_CUE_HASH=')
    if($aRows.Count -ne 6 -or $bRows.Count -ne 6) { throw "$Key did not capture six display frames" }
    $hashA=@();$hashB=@();$exact=$true
    for($i=0;$i -lt 6;$i++) {
        $p="^NW21_SIX_CUE_HASH=index:$i tick:$($Cue.sequence[$i]) rgba8_sha256:([a-f0-9]{64})$"
        $ma=[regex]::Match($aRows[$i],$p)
        $mb=[regex]::Match($bRows[$i],$p)
        if(-not $ma.Success -or -not $mb.Success) { throw "$Key invalid native frame hash order" }
        $hashA+=@($ma.Groups[1].Value)
        $hashB+=@($mb.Groups[1].Value)
        $same=$hashA[$i] -ceq $hashB[$i]
        $exact=$exact -and $same
        $summary.Add([ordered]@{kind='six_cue_parity';cue=$Key;index=$i;tick=$Cue.sequence[$i];
            ordinary=$hashA[$i];candidate=$hashB[$i];equal=$same})
    }
    return ($exact -and $hashA[2] -ceq $hashA[5] -and $hashB[2] -ceq $hashB[5] -and
            @($hashA[1..3] | Sort-Object -Unique).Count -ge 2)
}
function Get-SixTiming([string]$Key,$Cue,[string]$Label,[string]$Mode) {
    $name="six-$Key-$Label"
    $lines=Invoke-SixChild $name $Key $Cue $Mode $false
    $stages=@(Add-PostSplitTimings $lines $name $Cue $false $false)
    $frame=@($stages | Where-Object { $_.stage -ceq 'frame' })
    $primary=@($stages | Where-Object { $_.stage -ceq 'dispatch' -and $_.instruction -eq $Cue.primary.instruction -and $_.shader -eq $Cue.primary.shader })
    if($frame.Count -ne 1 -or $primary.Count -ne 1 -or $frame[0].min_ms -le 0 -or $primary[0].min_ms -le 0) {
        throw "$name lacks valid whole-frame or primary timestamps"
    }
    return [pscustomobject]@{stages=$stages;frame=$frame[0];primary=$primary[0]}
}
function Add-SixStages([string]$Key,$Cue,[string]$Label,$Measured) {
    foreach($stage in $Measured.stages) {
        $entry=$stage.stage
        if($stage.stage -ceq 'dispatch') {
            $binding=@($Cue.dispatches | Where-Object { $_.instruction -eq $stage.instruction -and $_.shader -eq $stage.shader })
            if($binding.Count -ne 1) { throw "$Key has an unbound measured dispatch" }
            $entry=$binding[0].entry
        }
        $summary.Add([ordered]@{kind='six_cue_gpu_ms';cue=$Key;arm=$Label;tick=$Cue.tick;stage=$stage.stage;
            entry=$entry;instruction=$stage.instruction;shader=$stage.shader;count=$stage.count;
            median_ms=$stage.median_ms;min_ms=$stage.min_ms;max_ms=$stage.max_ms})
    }
}
function Invoke-SixCueBatch {
    if($PresentMon -or $KeepFullFrames) { throw 'This fixed-tick six-cue bundle captures no playback, screenshots, or PresentMon' }
    $f=$receipt.six_cue_probe
    $keys=@('pre-d','pre-e','break','post-aa','post-ab','post-c')
    $package=$receipt.profiles.'2160p'.production_nwp_sha256
    $digest=$receipt.profiles.'2160p'.probe_exe_sha256
    if(($receipt.profiles.PSObject.Properties.Name -join ',') -cne '2160p' -or
       (@($f.cases.PSObject.Properties.Name | Sort-Object) -join ',') -cne (@($keys | Sort-Object) -join ',') -or
       $f.ordinary_head -cne 'f3460653852e5fad7210c51aca106b279f3c3a84' -or
       $package -cne 'cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af' -or
       $f.ordinary_package_sha256 -cne $package -or $f.diagnostic_only -isnot [bool] -or -not $f.diagnostic_only -or
       $f.additional_dispatches -ne 0 -or $f.additional_uav_barriers -ne 0 -or $f.additional_working_buffer_bytes -ne 0 -or
       $digest -cnotmatch '^[a-f0-9]{64}$' -or (Get-NW21Sha256 (Join-Path $root 'nw_cube_probe_2160p.exe')) -cne $digest) {
        throw 'Unqualified six-cue diagnostic archive identity'
    }
    $base='six-cue-baseline'
    $allOk=$true
    foreach($key in $keys) {
        try {
            $cue=$f.cases.$key
            Assert-SixCase $key $cue
            if($cue.action -ceq 'retained') {
                $summary.Add([ordered]@{kind='six_cue_retained';cue=$key;tick=$cue.tick;
                    attribution=$cue.attribution;reason=$cue.reason;measured_in_this_run=$false})
                continue
            }
            if($cue.action -ceq 'profile') {
                $t=Get-SixTiming $key $cue 'ordinary' $base
                Add-SixStages $key $cue 'ordinary' $t
                $summary.Add([ordered]@{kind='six_cue_attribution_only';cue=$key;tick=$cue.tick;reason=$cue.reason})
                continue
            }
            $a=Invoke-SixChild "six-$key-parity-ordinary" $key $cue $base $true
            $b=Invoke-SixChild "six-$key-parity-candidate" $key $cue $cue.mode $true
            if(-not (Test-SixParity $key $cue $a $b)) { throw "$key failed full-display or re-entry parity; no comparison accepted" }
            $results=@{}
            foreach($label in @('A1','B1','B2','A2')) {
                $mode=if($label.StartsWith('A')) { $base } else { $cue.mode }
                $results[$label]=Get-SixTiming $key $cue $label $mode
            }
            # Do not publish even partial comparative timings before every
            # independent sample process has passed its exact schedule gate.
            foreach($label in @('A1','B1','B2','A2')) { Add-SixStages $key $cue $label $results[$label] }
            foreach($stage in @('primary','frame')) {
                $a1=$results.A1.$stage.median_ms;$a2=$results.A2.$stage.median_ms
                $b1=$results.B1.$stage.median_ms;$b2=$results.B2.$stage.median_ms
                $summary.Add([ordered]@{kind='six_cue_comparison';cue=$key;tick=$cue.tick;stage=$stage;
                    a1=$a1;b1=$b1;b2=$b2;a2=$a2;paired_ab_percent=100.0*($a1-$b1)/$a1;
                    paired_ba_percent=100.0*($a2-$b2)/$a2;count_per_arm=7;warmups_per_arm=2;
                    full_display_and_reentry_parity=$true;metric='GPU timestamps, not display pacing'})
            }
        } catch {
            $allOk=$false
            $summary.Add([ordered]@{kind='six_cue_failed';cue=$key;detail=$_.Exception.Message})
            Write-Warning "Six-cue case $key failed; continuing independent cases."
        }
    }
    return $allOk
}

function Invoke-PostABRow {
    if($PresentMon -or $KeepFullFrames) { throw 'This focused AB row bundle uses neither PresentMon nor frame dumps' }
    $key='post-ab'
    $package=$receipt.profiles.'2160p'.production_nwp_sha256
    $cue=$receipt.post_probe.cues.$key
    $software=$receipt.post_probe.warp
    $canary='post-ab-row:169'
    $variants=@($cue.variants.PSObject.Properties)
    $original='91ae516a0ce67441837192810fd970711f6cf704a8194d3957da7b4c94b32264'
    $schedule=@(foreach($op in $cue.dispatches) { "$($op.instruction)/$($op.shader)" }) -join ','
    if($package -cne 'cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af' -or
       $receipt.post_probe.ordinary_package_sha256 -cne $package -or
       ($receipt.profiles.PSObject.Properties.Name -join ',') -cne '2160p' -or
       ($receipt.post_probe.cues.PSObject.Properties.Name -join ',') -cne $key -or
       $cue.index -ne 10 -or $cue.tick -ne 7273384 -or $cue.primary.instruction -ne 636 -or $cue.primary.shader -ne 169 -or
       ($cue.sequence -join ',') -cne '7076586,7076587,7273384,7734874,7734875,7273384' -or
       $cue.present -ne 677 -or
       $schedule -cne '632/170,634/171,636/169,639/172,642/173,645/174,648/175,651/176,654/177,657/178,660/179,663/180,666/181,669/182,676/228' -or
       $variants.Count -ne 1 -or $variants[0].Name -cne $canary -or
       $variants[0].Value.ordinary -cne $original -or
       $variants[0].Value.replacement -cnotmatch '^[a-f0-9]{64}$' -or
       $variants[0].Value.replacement -ceq $original) {
        throw 'AB row bundle is not bound to the exact native cue and single shader 169 replacement'
    }
    if($receipt.post_probe.diagnostic_only -isnot [bool] -or -not $receipt.post_probe.diagnostic_only -or
       $receipt.post_probe.additional_dispatches -ne 0 -or $receipt.post_probe.additional_uav_barriers -ne 0 -or
       $receipt.post_probe.additional_working_buffer_bytes -ne 0 -or
       $software.cue -cne 'c_post_ab' -or $software.tick -ne $cue.tick -or $software.scope -cne 'native-WARP-primary' -or
       ($software.strip -join ',') -cne '3840,128' -or $software.exact -isnot [bool] -or -not $software.exact -or
       $software.ordinary_hits -le 0 -or $software.ordinary_hits -gt (3840*128) -or
       $software.ordinary_hits -ne $software.row_hits -or $software.driver -cnotmatch '^[^\s]+$' -or
       $software.image_sha256 -cnotmatch '^[a-f0-9]{64}$' -or $software.normals_sha256 -cnotmatch '^[a-f0-9]{64}$') {
        throw 'AB row bundle lacks qualified exact nonempty native WARP proof or changes the ordinary schedule'
    }
    $bin=Join-Path $root 'nw_cube_probe_2160p.exe'
    $digest=$receipt.profiles.'2160p'.probe_exe_sha256
    if($digest -cnotmatch '^[a-f0-9]{64}$' -or (Get-NW21Sha256 $bin) -cne $digest) {
        throw 'UHD AB row executable does not match the build receipt'
    }
    $base='post-baseline';$row='post-ab-row'
    $a=Invoke-Cube 2160 'post-ab-row-parity-ordinary' @('--verify-post-ab-row',$base)
    $b=Invoke-Cube 2160 'post-ab-row-parity-candidate' @('--verify-post-ab-row',$row)
    if(-not (Add-PostSplitParity $a $b $key $cue $true)) {
        throw 'AB row full-frame or re-entry parity failed; no GPU performance comparison accepted'
    }

    # Counterbalance process order. Keep all comparisons private until four
    # complete timestamp receipts have passed, so no partial speed claim can escape.
    $accepted=@{}
    foreach($label in @('A1','B1','B2','A2')) {
        $mode=if($label.StartsWith('A')) { $base } else { $row }
        $case="post-ab-row-$label"
        $lines=Invoke-Cube 2160 $case @('--profile-post-ab-row',$mode)
        $timings=@(Add-PostSplitTimings $lines $case $cue $false $false)
        $frame=@($timings | Where-Object stage -ceq 'frame')
        $primary=@($timings | Where-Object { $_.stage -ceq 'dispatch' -and $_.instruction -eq 636 -and $_.shader -eq 169 })
        if($frame.Count -ne 1 -or $primary.Count -ne 1 -or $frame[0].min_ms -le 0 -or $primary[0].min_ms -le 0) {
            throw "$case missing positive whole-frame or AB primary timestamps"
        }
        $accepted[$label]=@($frame[0],$primary[0])
    }
    foreach($label in @('A1','B1','B2','A2')) {
        foreach($timing in $accepted[$label]) {
            $timing.kind='post_ab_row_gpu_ms'
            $summary.Add($timing)
        }
    }
    for($stage=0;$stage -lt 2;$stage++) {
        $summary.Add([ordered]@{kind='post_ab_row_comparison';tick=$cue.tick;stage=$accepted.A1[$stage].stage;
            shader=$accepted.A1[$stage].shader;sample_count_per_process=7;warmups_per_process=2;
            paired_ab_percent=100.0*($accepted.A1[$stage].median_ms-$accepted.B1[$stage].median_ms)/$accepted.A1[$stage].median_ms;
            paired_ba_percent=100.0*($accepted.A2[$stage].median_ms-$accepted.B2[$stage].median_ms)/$accepted.A2[$stage].median_ms;
            metric='GPU timestamps, not display pacing';full_display_and_reentry_parity=$true})
    }
}

function Invoke-PostSplit {
    if($PresentMon -or $KeepFullFrames) { throw 'This focused bundle uses neither PresentMon nor frame dumps' }
    if($receipt.post_probe.ordinary_package_sha256 -cne $receipt.profiles.'2160p'.production_nwp_sha256) {
        throw 'The post split baseline is not the ordinary UHD package'
    }
    $selections=[ordered]@{'post-aa'=@(6888904,561,148);'post-ab'=@(7273384,636,169)}
    $retained=[ordered]@{'post-aa'=@(58.70592,49.309152,0.840);'post-ab'=@(55.650144,51.426048,0.924)}
    $priorHead='4647482c0603bcc59b5104fd304b7ca99f00f32e'
    if($postStage -or $postTap) {
        $prior=$receipt.previous_ordinary
        $gpu=$prior.gpu
        if($prior.head -cne $priorHead -or $prior.package_sha256 -cne $receipt.post_probe.ordinary_package_sha256 -or
           $gpu.vendor -cne '10DE' -or $gpu.device -cne '2C05' -or $gpu.driver -cne '32.0.16.1088' -or
           [long]$prior.artifact_id -ne 15784927861) {
            throw 'Retained ordinary GPU measurements are not bound to the historical UHD package and adapter'
        }
    }
    $needsSplit=@{}
    foreach($key in $selections.Keys) {
        $cue=$receipt.post_probe.cues.$key
        $tuple=$selections[$key]
        if($cue.tick -ne $tuple[0] -or $cue.primary.instruction -ne $tuple[1] -or $cue.primary.shader -ne $tuple[2] -or
           $cue.spare_shader -ne 1) { throw "$key does not match the admitted cue and split" }
        if($postTap) {
            $package=$receipt.profiles.'2160p'.production_nwp_sha256
            if($package -cne 'cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af') {
                throw 'Primary taps require the pinned ordinary UHD package'
            }
            $spec=Get-PostTapSpec $key
            Assert-PostTapManifest $key $cue $spec
            $modes=@("$key-split","$key-fused-tap","$key-split-tap")
            if($key -ceq 'post-aa') { $modes+=@("$key-fused-arith","$key-split-arith") }
            foreach($mode in $modes) { $null=Get-PostTapVariantRows $key $cue $spec $package $mode }
        }
        if($postStage -or $postTap) {
            $evidence=$retained[$key]
            $previous=$prior.cues.$key
            if($previous.tick -ne $cue.tick -or $previous.primary_shader -ne $tuple[2] -or [decimal]$previous.frame_ms -ne [decimal]$evidence[0] -or
               [decimal]$previous.primary_ms -ne [decimal]$evidence[1] -or [decimal]$previous.share -ne [decimal]$evidence[2]) {
                throw "$key retained ordinary GPU medians no longer match the recorded result"
            }
            $summary.Add([ordered]@{kind='post_split_prior_ordinary';cue=$key;tick=$cue.tick;
                instruction=$tuple[1];shader=$tuple[2];prior_head=$priorHead;artifact_id=$prior.artifact_id;
                source='https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7396089361';
                prior_archive='nw21-result-73320e043409.zip';hardware='10DE:2C05';driver='32.0.16.1088';
                count=7;warmups=2;frame_median_ms=$evidence[0];primary_median_ms=$evidence[1];
                primary_share_percent=100*[decimal]$evidence[2];measured_in_this_run=$false})
            $needsSplit[$key]=$true
            continue
        }
        $case="$key-ordinary"
        $lines=Invoke-Cube 2160 $case @('--profile-post-split',$key,'post-baseline')
        $rows=@(Add-PostSplitTimings $lines $case $cue $false)
        $frame=@($rows | Where-Object { $_.stage -ceq 'frame' })[0]
        $top=@($rows | Where-Object { $_.stage -ceq 'dispatch' } |
            Sort-Object -Property @{Expression='median_ms';Descending=$true},instruction)[0]
        $share=$top.median_ms/$frame.median_ms
        $needsSplit[$key]=$top.instruction -eq $tuple[1] -and $top.shader -eq $tuple[2] -and $share -ge 0.5
        $summary.Add([ordered]@{kind='post_split_dominance';cue=$key;tick=$cue.tick;top_shader=$top.shader;
            top_instruction=$top.instruction;share_of_frame_medians=$share;run_split=$needsSplit[$key]})
    }
    foreach($key in $selections.Keys) {
        if(-not $needsSplit[$key]) { continue }
        $cue=$receipt.post_probe.cues.$key
        $mode="$key-split"
        $a=Invoke-Cube 2160 "$key-parity-ordinary" @('--verify-post-split',$key,'post-baseline')
        $b=Invoke-Cube 2160 "$key-parity-split" @('--verify-post-split',$key,$mode)
        if(-not (Add-PostSplitParity $a $b $key $cue)) {
            $summary.Add([ordered]@{kind='post_split_not_timed';cue=$key;reason='full-frame or re-entry parity mismatch'})
            if($postTap) { Invoke-PostTapWitness $key $cue }
            elseif($postStage) { Add-PostSplitStageWitness $key $cue }
            continue
        }
        $case="$key-phase-timing"
        $rows=Invoke-Cube 2160 $case @('--profile-post-split',$key,$mode)
        $null=Add-PostSplitTimings $rows $case $cue $true
        $summary.Add([ordered]@{kind='post_split_measurement';cue=$key;
            scope='direct separate GPU dispatches; includes hit transport and a handoff barrier, not fused cost or FPS'})
    }
}
function Add-BreakTimings([string[]]$Lines,[string]$Case) {
    $tickCounts=@{}
    $runs=@{}
    $stages=@{}
    foreach($line in $Lines) {
        if($line -notmatch '^NW_GPU_STAGE_V1=(\d+),(\d+),([a-z_]+),(\d+),(\d+),(\d+),(\d+),(\d+),(\d+)$') { continue }
        $frame=$Matches[1];$tick=$Matches[2];$kind=$Matches[3];$instruction=$Matches[4];$sid=$Matches[5]
        if($kind -eq 'frame') {
            if(-not $tickCounts.ContainsKey($tick)) { $tickCounts[$tick]=0 }
            $tickCounts[$tick]++
            $runs[$frame]=($tickCounts[$tick] -gt 2)
        }
        if(-not $runs.ContainsKey($frame) -or -not $runs[$frame]) { continue }
        $key="$tick/${kind}/$instruction/$sid"
        if(-not $stages.ContainsKey($key)) { $stages[$key]=[System.Collections.Generic.List[double]]::new() }
        $delta=[decimal]$Matches[8]-[decimal]$Matches[7]
        $stages[$key].Add(1000.0*[double]$delta/[double]$Matches[9])
    }
    foreach($tick in @('4917546','5513701')) {
        if($tickCounts[$tick] -ne 9 -or @($stages["$tick/frame/4294967295/0"]).Count -ne 7 -or
           @($stages["$tick/dispatch/482/128"]).Count -ne 7 -or @($stages["$tick/dispatch/486/127"]).Count -ne 7) { throw "Missing whole-frame, prepare or primary samples at $tick" }
    }
    if($tickCounts.Count -ne 2) { throw 'Unexpected c_break tick' }
    $rows=foreach($key in $stages.Keys) {
        $parts=$key.Split('/')
        $v=@($stages[$key] | Sort-Object)
        if($v.Count -ne 7) { throw "Incomplete stage $key" }
        [ordered]@{kind=$parts[1];case=$Case;tick=[int]$parts[0];instruction=[long]$parts[2];shader=[int]$parts[3];
                   count=$v.Count;median_ms=$v[3];min_ms=$v[0];max_ms=$v[6]}
    }
    foreach($row in ($rows | Sort-Object -Property @{Expression={$_.tick}},@{Expression={$_.median_ms};Descending=$true})) {
        $summary.Add($row)
    }
}
function Add-BreakParity([string[]]$Baseline,[string[]]$Candidate) {
    $expected=@(4608010,4608011,4917546,5513701,6418299,6418300,4917546)
    $a=@($Baseline -match '^NW21_BREAK_HASH=')
    $b=@($Candidate -match '^NW21_BREAK_HASH=')
    if($a.Count -ne $expected.Count -or $b.Count -ne $expected.Count) { throw 'Incomplete c_break parity sequence' }
    $equal=$true
    for($i=0;$i -lt $expected.Count;$i++) {
        $pattern="^NW21_BREAK_HASH=index:${i} tick:$($expected[$i]) rgba8_sha256:([a-f0-9]{64})$"
        $matchA=[regex]::Match($a[$i],$pattern)
        $matchB=[regex]::Match($b[$i],$pattern)
        if(-not $matchA.Success -or -not $matchB.Success) { throw "Invalid parity row $i" }
        $old=$matchA.Groups[1].Value; $new=$matchB.Groups[1].Value
        $summary.Add([ordered]@{kind='c_break_parity';index=$i;tick=$expected[$i];baseline=$old;candidate=$new;equal=($old -ceq $new)})
        $equal=$equal -and $old -ceq $new
    }
    if(-not $equal -or $a[2].Split(' ')[2] -cne $a[6].Split(' ')[2] -or
       $b[2].Split(' ')[2] -cne $b[6].Split(' ')[2]) {
        throw 'Full-frame or re-entry parity failed; no c_break speed comparison accepted'
    }
}
function Add-BreakFailureWitness {
    foreach($spec in @(
        @('raw-primary-baseline','--probe-break-primary','break-baseline','NW21_PRIMARY_WITNESS'),
        @('raw-primary-cache','--probe-break-primary','break-height-cache','NW21_PRIMARY_WITNESS'),
        @('signed-heights-fast','--probe-break-heights','break-vertices-fast','NW21_HEIGHT_WITNESS'),
        @('signed-heights-precise','--probe-break-heights','break-vertices-precise','NW21_HEIGHT_WITNESS')
    )) {
        try {
            $lines=Invoke-Cube 2160 $spec[0] @($spec[1],$spec[2],'4917546') $false $false
            $rows=@($lines -match ('^'+$spec[3]+'='))
            if($rows.Count -ne 1) { throw 'Missing focused stage witness' }
            $summary.Add([ordered]@{kind='failure_stage_witness';case=$spec[0];receipt=$rows[0]})
        } catch {
            $summary.Add([ordered]@{kind='failure_stage_witness';case=$spec[0];error=$_.Exception.Message})
        }
    }
}
try {
    if($sixCue) {
        if(-not (Invoke-SixCueBatch)) { throw 'One or more six-cue cases failed. The result ZIP contains outcomes for all six.' }
        $summary.Add([ordered]@{kind='complete';success=$true;scope=$receipt.scope})
        return
    }
    if($postRow) {
        Invoke-PostABRow
        $summary.Add([ordered]@{kind='complete';success=$true;scope=$receipt.scope})
        return
    }
    if($postPacket) {
        Invoke-PostABPacket
        $summary.Add([ordered]@{kind='complete';success=$true;scope=$receipt.scope})
        return
    }
    if($postSplit) {
        Invoke-PostSplit
        $summary.Add([ordered]@{kind='complete';success=$true;scope=$receipt.scope})
        return
    }
    if($preHeight) {
        Invoke-PreHeight
        $summary.Add([ordered]@{kind='complete';success=$true;scope='pre_height_ab'})
        return
    }
    if($playback) {
        if($PresentMon -or $KeepFullFrames) { throw 'This one-pass playback capture needs no PresentMon or frame dumps' }
        $lines=Invoke-Cube 2160 'play-shipping-uhd' @('--playback-cadence')
        Add-ShippingCadence $lines $receipt.profiles.'2160p'.production_nwp_sha256 $receipt.shipping_identity.score_sha256
        $summary.Add([ordered]@{kind='complete';success=$true;scope=$receipt.scope})
        return
    }
    if($focus) {
        if($PresentMon) { throw 'This artifact needs only fixed-tick GPU data; omit PresentMon' }
        $baseline=Invoke-Cube 2160 'parity-break-baseline' @('--verify-c-break-parity','break-baseline')
        $candidate=Invoke-Cube 2160 'parity-break-height-cache' @('--verify-c-break-parity','break-height-cache')
        try { Add-BreakParity $baseline $candidate } catch {
            $parityFailure=$_
            Add-BreakFailureWitness
            throw $parityFailure
        }
        $round=0
        foreach($mode in @('break-baseline','break-height-cache','break-height-cache','break-baseline')) {
            $round++
            $case="c_break-$round-$mode"
            $lines=Invoke-Cube 2160 $case @('--profile-c-break',$mode)
            Add-BreakTimings $lines $case
        }
        $summary.Add([ordered]@{kind='complete';success=$true;scope='c_break_ab'})
        return
    }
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
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::CreateFromDirectory($return,$zip)
    Write-Host "Return only: $zip"
}
