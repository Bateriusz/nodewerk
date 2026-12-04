# Exercise the exact owner-script process functions in Windows PowerShell 5.1,
# with real native exit codes and both redirected streams. No D3D/WASAPI.
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) {
    throw 'This regression must run under Windows PowerShell 5.1'
}
$source=Join-Path (Split-Path -Parent $PSScriptRoot) 'tools/run-nw21-probes.ps1'
$tokens=$null; $errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$errors)
if($errors.Count) { throw ($errors -join [Environment]::NewLine) }
$names=@('Start-NW21ProbeChild','Complete-NW21ProbeChild','Stop-NW21ProbeChild','Add-BreakTimings','Add-BreakParity','Add-ShippingCadence','Get-NW21Sha256','Add-PreHeightTimings','Add-PreHeightParity','Add-PostSplitTimings','Add-PostSplitParity','Assert-PostSplitWitnessIdentity','Add-PostSplitWitness','Get-PostTapSpec','Get-PostTapFieldNames','Assert-PostTapManifest','Get-PostTapVariantRows','Assert-PostTapIdentity','Add-PostTapWitness','Add-PostABPacketWitness','Get-SixCaseSpec')
foreach($name in $names) {
    $functions=@($ast.FindAll({
        param($node)
        $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name
    },$false))
    if($functions.Count -ne 1) { throw "Missing unique production function $name" }
    . ([ScriptBlock]::Create($functions[0].Extent.Text))
}
$temp=Join-Path ([IO.Path]::GetTempPath()) ('NW21 owner experience '+[guid]::NewGuid().ToString('N'))
$null=New-Item -ItemType Directory -Path $temp
try {
    $digestFixture=Join-Path $temp 'three bytes.txt'
    [IO.File]::WriteAllBytes($digestFixture,[byte[]]@(97,98,99))
    if((Get-NW21Sha256 $digestFixture) -cne 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad') {
        throw 'Native .NET SHA-256 receipt fingerprint is wrong'
    }
    @'
param([int]$PauseMs=0,[int]$ReturnCode=0,[int]$BlockSize=16)
[Console]::WriteLine('fixture-start')
[Console]::Out.Flush()
[Console]::Error.WriteLine('fixture-stderr-start')
[Console]::Error.Flush()
if($PauseMs -gt 0) { Start-Sleep -Milliseconds $PauseMs }
# Write more than a pipe buffer to each stream: draining them in sequence
# would deadlock when the process waits on the other one.
[Console]::WriteLine('O'*$BlockSize)
[Console]::Error.WriteLine('E'*$BlockSize)
[Console]::WriteLine('fixture-end')
[Console]::Error.WriteLine('fixture-stderr-end')
exit $ReturnCode
'@ | Set-Content -LiteralPath (Join-Path $temp 'child.ps1') -Encoding ASCII
    $exe=Join-Path $PSHOME 'powershell.exe'
    $base=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File','child.ps1')
    foreach($case in @(
        @{name='fast-zero';args=@('0','0','16');code=0;size=16},
        @{name='fast-nonzero';args=@('0','23','16');code=23;size=16},
        @{name='delayed-large-logs';args=@('100','0','131072');code=0;size=131072}
    )) {
        $out=Join-Path $temp "$($case.name).out"
        $err=Join-Path $temp "$($case.name).err"
        $child=Start-NW21ProbeChild $exe ($base+$case.args) $temp $out $err
        try {
            $code=Complete-NW21ProbeChild $child 30000 $case.name
            if($code -isnot [int] -or $code -ne $case.code) { throw "Wrong native code $code for $($case.name)" }
        } finally { Stop-NW21ProbeChild $child }
        $stdout=[IO.File]::ReadAllLines($out)
        $stderr=[IO.File]::ReadAllLines($err)
        if($stdout.Count -ne 3 -or $stdout[0] -cne 'fixture-start' -or
           $stdout[1].Length -ne $case.size -or $stdout[2] -cne 'fixture-end' -or
           $stderr.Count -ne 3 -or $stderr[0] -cne 'fixture-stderr-start' -or
           $stderr[1].Length -ne $case.size -or $stderr[2] -cne 'fixture-stderr-end') {
           throw "Incomplete redirected logs for $($case.name)"
        }
    }
    # PresentMon-style concurrent sidecar: each process must retain its own
    # native handle, exit status, and separate logs.
    $player=Start-NW21ProbeChild $exe ($base+@('300','0','16')) $temp (Join-Path $temp 'player.out') (Join-Path $temp 'player.err')
    $observer=$null
    try {
        $observer=Start-NW21ProbeChild $exe ($base+@('0','23','16')) $temp (Join-Path $temp 'observer.out') (Join-Path $temp 'observer.err')
        if((Complete-NW21ProbeChild $player 30000 'player') -ne 0 -or
           (Complete-NW21ProbeChild $observer 30000 'observer') -ne 23) {
            throw 'Overlapping child exit statuses were not independent'
        }
    } finally {
        try { Stop-NW21ProbeChild $observer } finally { Stop-NW21ProbeChild $player }
    }
    $out=Join-Path $temp 'deadline.out'
    $err=Join-Path $temp 'deadline.err'
    $child=Start-NW21ProbeChild $exe ($base+@('30000','0','16')) $temp $out $err
    try {
        # Wait until the fixture has written its pre-timeout output. The
        # shared handles allow reading existing bytes without closing them.
        $sw=[Diagnostics.Stopwatch]::StartNew()
        while((Get-Item -LiteralPath $out).Length -eq 0 -and $sw.ElapsedMilliseconds -lt 10000) {
            Start-Sleep -Milliseconds 20
        }
        if((Get-Item -LiteralPath $out).Length -eq 0) { throw 'Timeout fixture never reached its pause' }
        $null=Complete-NW21ProbeChild $child 150 'deadline regression'
        throw 'Missing timeout'
    } catch {
        if($_.Exception.Message -notlike 'deadline regression timed out*') { throw }
    } finally { Stop-NW21ProbeChild $child }
    if([IO.File]::ReadAllText($out) -notmatch 'fixture-start' -or
       [IO.File]::ReadAllText($err) -notmatch 'fixture-stderr-start') {
        throw 'Timed-out child did not preserve both partial logs'
    }
    # Instrumented frame rows use large raw GPU timestamp counters. Check
    # the exact owner aggregation, seven warm samples and stage mapping.
    $summary=[System.Collections.Generic.List[object]]::new()
    $rows=[System.Collections.Generic.List[string]]::new()
    $frame=0
    foreach($tick in @(4917546,5513701)) {
        for($ix=0;$ix -lt 9;$ix++) {
            $rows.Add("NW_GPU_STAGE_V1=$frame,$tick,frame,4294967295,0,$tick,1700000000000000000,1700000000083000000,1000000000")
            $rows.Add("NW_GPU_STAGE_V1=$frame,$tick,dispatch,482,128,$tick,1700000000000000000,1700000000000200000,1000000000")
            $rows.Add("NW_GPU_STAGE_V1=$frame,$tick,dispatch,486,127,$tick,1700000000000000000,1700000000060000000,1000000000")
            $frame++
        }
    }
    Add-BreakTimings ($rows.ToArray()) "cache-arm"
    if($summary.Count -ne 6 -or @($summary | Where-Object { $_.shader -eq 127 -and $_.median_ms -eq 60 -and ($_.count -eq 7) -and $_.case -eq "cache-arm" }).Count -ne 2) {
        throw 'Focused GPU median, dispatch identity or sample count changed'
    }
    $old=@();$index=0
    foreach($t in @(4608010,4608011,4917546,5513701,6418299,6418300,4917546)) {
        $old+=("NW21_BREAK_HASH=index:$index tick:$t rgba8_sha256:"+('a'*64))
        $index++
    }
    Add-BreakParity $old $old
    if($summary.Count -ne 13) { throw 'Seven full-frame parity checks were not retained' }
    $wrong=$old.Clone()
    $wrong[6]=$wrong[6].Replace(('a'*64),('b'*64))
    try {
        Add-BreakParity $old $wrong
        throw 'Modified parity hash was accepted'
    } catch { if($_.Exception.Message -notlike 'Full-frame or re-entry parity failed*') { throw } }
    $summary.Clear()
    $sha='a'*64
    $score='b'*64
    $native='NW21_NATIVE=tick:0 render:3840x2160 output_rgba32f_bytes:132710400 display:3840x2160 backbuffer:3840x2160 buffer_count:2 dxgi_source:3840x2160 client:3840x2160 per_monitor_dpi:192 monitor:0,0,4096,2160 monitor_contains_client:1 native_extent:1 presented:1 package_sha256:'+$sha
    $fixture=@($native,'NW21_ADAPTER=vendor:10DE device:2C05 name:"NVIDIA GeForce RTX 5070 Ti" driver:fixture software:0 package_plan_bytes:1',
       "NW20_AUDIO_FORMAT=NWAS4 NW20_SCORE_SHA256=$score",
       'NW20_PLAYBACK=natural tick:10368422 visible_cues:15 coda:0 presentation_end_tick:10368023 closing_caption_presented:1',
       'NW20_LAST_CUE=14 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0')
    foreach($i in (0..14)) { $fixture+=('NW20_PRESENTED_CUE=cue:'+$i+' name:"fixture"') }
    $fixture+=@('NW21_CADENCE=app_present_return qpc_frequency:1000 count:9',
       'NW21_APP_PRESENT=4608010,7,1700000000000000000',
       'NW21_APP_PRESENT=4799999,8,1700000000000000050',
       'NW21_APP_PRESENT=4800000,8,1700000000000000250',
       'NW21_APP_PRESENT=4900000,8,1700000000000000260',
       'NW21_APP_PRESENT=5100000,8,1700000000000000290',
       'NW21_APP_PRESENT=5450000,8,1700000000000000300',
       'NW21_APP_PRESENT=5513701,8,1700000000000000320',
       'NW21_APP_PRESENT=5600000,8,1700000000000000360',
       'NW21_APP_PRESENT=6418300,9,1700000000000000460')
    Add-ShippingCadence $fixture $sha $score
    if($summary.Count -ne 4 -or $summary[0].count -ne 6 -or $summary[0].p50 -ne 20 -or $summary[0].p95 -ne 200 -or
       $summary[1].count -ne 2 -or $summary[1].p50 -ne 10 -or $summary[1].p95 -ne 30 -or
       $summary[2].count -ne 2 -or $summary[2].p50 -ne 20 -or $summary[2].p95 -ne 40 -or
       $summary[3].present_returns -ne 9 -or $summary[3].audio_underruns -ne 0) {
        throw 'Incorrect same-window interval, large integer QPC or native audio output'
    }
    $invalid=$fixture.Clone()
    $invalid[4]='NW20_LAST_CUE=14 AUDIO_UNDERRUNS=1 AUDIO_CLOCK_DISCONTINUITIES=0'
    try {
        Add-ShippingCadence $invalid $sha $score
        throw 'Audio underrun was accepted'
    } catch { if($_.Exception.Message -notlike 'Ordinary native UHD playback*') { throw } }
    $brokenCount=$fixture.Clone()
    $brokenCount[20]=$brokenCount[20].Replace('count:9','count:10')
    try {
        Add-ShippingCadence $brokenCount $sha $score
        throw 'Missing QPC row was accepted'
    } catch { if($_.Exception.Message -notlike 'Incomplete application Present-return sample count*') { throw } }
    # Execute the owner's exact one-line entry point with a harmless console
    # fixture. Check real archive/error semantics without a display or audio.
    $shipping=Join-Path $temp 'shipping-collector'
    $null=New-Item -ItemType Directory -Path $shipping
    $deliveredScript=Join-Path $shipping 'run-nw21-probes.ps1'
    $deliveredExe=Join-Path $shipping 'the-cube.exe'
    Copy-Item -LiteralPath $source -Destination $deliveredScript
    $body=($fixture | ForEach-Object { 'Console.WriteLine(@"'+$_.Replace('"','""')+'");' }) -join [Environment]::NewLine
    $entry=@"
using System;
public static class ShippingCadenceFixture {
    public static int Main(string[] args) {
        if (args.Length != 1 || args[0] != "--playback-cadence") return 23;
        $body
        return 0;
    }
}
"@
    Add-Type -TypeDefinition $entry -OutputAssembly $deliveredExe -OutputType ConsoleApplication
    $manifest=@{schema=1;pr=70;pr_head=('c'*40);scope='ordinary_uhd_playback';
        script_sha256=(Get-NW21Sha256 $deliveredScript);
        profiles=@{'2160p'=@{shipping_exe_sha256=(Get-NW21Sha256 $deliveredExe);
            production_nwp_sha256=$sha}};
        shipping_identity=@{score_sha256=$score}}
    $manifest | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $shipping 'build-receipt.json') -Encoding ASCII
    $out=Join-Path $temp 'shipping.out'
    $err=Join-Path $temp 'shipping.err'
    $collect=Start-NW21ProbeChild $exe @('-NoProfile','-ExecutionPolicy','Bypass','-File','run-nw21-probes.ps1') $shipping $out $err
    try {
        if((Complete-NW21ProbeChild $collect 30000 'shipping owner command') -ne 0) {
            throw "Shipping collector returned an error: $([IO.File]::ReadAllText($err))"
        }
    } finally { Stop-NW21ProbeChild $collect }
    $zips=@(Get-ChildItem -LiteralPath $shipping -Filter 'nw21-result-*.zip')
    if($zips.Count -ne 1 -or $zips[0].Length -ge 1048576) { throw 'Expected one compact result archive' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive=[IO.Compression.ZipFile]::OpenRead($zips[0].FullName)
    try {
        $names=@($archive.Entries | ForEach-Object FullName | Sort-Object)
        if(($names -join ',') -cne 'build-receipt.json,play-shipping-uhd.log,play-shipping-uhd.stderr.log,summary.json') {
            throw 'Unexpected owner archive contents'
        }
        $summaryFile=$archive.GetEntry('summary.json')
        $reader=[IO.StreamReader]::new($summaryFile.Open())
        try { $received=$reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        if($received[-1].scope -cne 'ordinary_uhd_playback' -or -not $received[-1].success -or $received[0].p95 -ne 200) {
            throw 'The owner entry point did not produce validated playback results'
        }
    } finally { $archive.Dispose() }
    # Use realistic stages and prove that warmups, integer counters,
    # independent selected ticks and both re-entry/arm parity are honored.
    $summary.Clear()
    $cue=[pscustomobject]@{slow=2400906;other=2304005;sequence=@(1974861,1974862,2400906,2304005,2633148,2633149,2400906);
        prepare=[pscustomobject]@{instruction=224;shader=58};primary=[pscustomobject]@{instruction=228;shader=57};
        dispatches=@([pscustomobject]@{instruction=224;shader=58},[pscustomobject]@{instruction=228;shader=57})}
    $rows=[System.Collections.Generic.List[string]]::new()
    $frame=0
    foreach($tick in @($cue.slow,$cue.other)) {
        for($i=0;$i -lt 9;$i++) {
            $rows.Add("NW_GPU_STAGE_V1=$frame,$tick,frame,4294967295,0,$tick,1700000000000000000,1700000000067000000,1000000000")
            $rows.Add("NW_GPU_STAGE_V1=$frame,$tick,dispatch,224,58,$tick,1700000000000000000,1700000000000100000,1000000000")
            $rows.Add("NW_GPU_STAGE_V1=$frame,$tick,dispatch,228,57,$tick,1700000000000000000,1700000000060000000,1000000000")
            $frame++
        }
    }
    $gpu=@(Add-PreHeightTimings ($rows.ToArray()) 'fixture' $cue)
    if($gpu.Count -ne 6 -or $summary.Count -ne 6 -or @($gpu | Where-Object {
        $_.shader -eq 57 -and $_.median_ms -eq 60 -and $_.count -eq 7 }).Count -ne 2) {
        throw 'Wrong two-cue diagnostic GPU aggregation'
    }
    $hashRows=@()
    for($i=0;$i -lt 7;$i++) { $hashRows+=("NW21_PRE_HEIGHT_HASH=index:$i tick:$($cue.sequence[$i]) rgba8_sha256:"+('f'*64)) }
    if(-not (Add-PreHeightParity $hashRows $hashRows 'pre-c' $cue) -or $summary.Count -ne 13) {
        throw 'Expected all seven complete parity rows'
    }
    $changed=$hashRows.Clone()
    $changed[2]=$changed[2].Replace(('f'*64),('e'*64))
    if(Add-PreHeightParity $hashRows $changed 'pre-c' $cue) { throw 'Mismatched pre-height pixels were accepted' }
    if(Add-PreHeightParity $changed $changed 'pre-c' $cue) { throw 'Mismatched re-entry pixels were accepted' }
    # Run the new collector end-to-end without hardware. post-aa is primary
    # dominated and gets both parity arms and the directly delimited phases;
    # post-ab deliberately has a different top dispatch and is not split.
    $aa=[pscustomobject]@{tick=6888904;sequence=@(6418299,6418300,6888904,7076586,7076587,6888904);
        primary=[pscustomobject]@{instruction=561;shader=148};present=621;spare_shader=1;
        dispatches=@([pscustomobject]@{instruction=557;shader=149},
                     [pscustomobject]@{instruction=561;shader=148},[pscustomobject]@{instruction=618;shader=228});variants=@{
        'post-aa-split:1'=@{ordinary=('a'*64);replacement=('b'*64)};
        'post-aa-split:148'=@{ordinary=('c'*64);replacement=('d'*64)}}}
    $ab=[pscustomobject]@{tick=7273384;sequence=@(7076586,7076587,7273384,7734874,7734875,7273384);
        primary=[pscustomobject]@{instruction=636;shader=169};present=677;spare_shader=1;
        dispatches=@([pscustomobject]@{instruction=632;shader=170},
                     [pscustomobject]@{instruction=636;shader=169},[pscustomobject]@{instruction=674;shader=228});variants=@{
        'post-ab-split:1'=@{ordinary=('a'*64);replacement=('e'*64)};
        'post-ab-split:169'=@{ordinary=('f'*64);replacement=('0'*64)}}}
    function New-PostFixture($Cue,[string]$Arm,[bool]$Parity) {
        $tick=$Cue.tick
        $split=$Arm -ne 'post-baseline'
        $rows=[System.Collections.Generic.List[string]]::new()
        $adds=if($split) { 2 } else { 0 }
        $rows.Add("NW21_DIAGNOSTIC_VARIANT=$Arm baseline_package_sha256:$sha modified_shaders:$adds")
        if($split) {
            foreach($entry in @($Cue.variants.GetEnumerator() | Where-Object { $_.Key -clike "${Arm}:*" })) {
                $slot=$entry.Key.Split(':')[1]
                $rows.Add("NW21_SHADER_DELTA=id:$slot from:$($entry.Value.ordinary) to:$($entry.Value.replacement)")
            }
        }
        $first=if($Parity) { $Cue.sequence[0] } else { $tick }
        $rows.Add($native.Replace('tick:0',"tick:$first"))
        $rows.Add('NW21_ADAPTER=vendor:10DE device:2C05 name:"NVIDIA GeForce RTX 5070 Ti" driver:32.0.16.1088 software:0 fixture:1')
        if($Parity) {
            for($i=0;$i -lt 6;$i++) {
                $digest=(('012345'[($i%5)]).ToString()*64)
                if($i -eq 5) { $digest='2'*64 }
                $rows.Add("NW21_POST_SPLIT_HASH=index:$i tick:$($Cue.sequence[$i]) rgba8_sha256:$digest")
            }
            return $rows
        }
        for($i=0;$i -lt 9;$i++) {
            $start=1700000000000000000L+$i*100000000L
            $finish=$start+67000000L
            $at=$start
            $rows.Add("NW_GPU_STAGE_V1=$i,$tick,frame,4294967295,0,$tick,$start,$finish,1000000000")
            for($j=0;$j -lt $Cue.dispatches.Count;$j++) {
                $slot=$Cue.dispatches[$j]
                $stages=@('dispatch')
                $ids=@($slot.shader)
                $costs=@(100000L)
                if($j -eq 1) {
                    if($split) {
                        $stages=@('post_trace','post_handoff','post_shade');$ids=@($slot.shader,0,1)
                        $costs=@(21000000L,2500000L,12000000L)
                    } elseif($tick -eq 6888904) { $costs=@(60000000L) }
                    else { $costs=@(19000000L) }
                    if($i -lt 2) { $costs[0]+=100000L }
                } elseif($j -eq 2 -and $tick -eq 7273384) { $costs=@(39000000L) }
                for($k=0;$k -lt $stages.Count;$k++) {
                    $stop=$at+$costs[$k]
                    $rows.Add("NW_GPU_STAGE_V1=$i,$tick,$($stages[$k]),$($slot.instruction),$($ids[$k]),$tick,$at,$stop,1000000000")
                    $at=$stop
                }
            }
            foreach($stage in @('display_dispatch','display_copy')) {
                $stop=$at+10000L
                $rows.Add("NW_GPU_STAGE_V1=$i,$tick,$stage,$($Cue.present),0,$tick,$at,$stop,1000000000")
                $at=$stop
            }
            $rows.Add("NW21_WARM_SAMPLE=tick:$tick index:$i measured:$([int]($i -ge 2))")
        }
        return $rows
    }
    $post=@(
        @{argv='--profile-post-split,post-aa,post-baseline';rows=@(New-PostFixture $aa 'post-baseline' $false)},
        @{argv='--profile-post-split,post-ab,post-baseline';rows=@(New-PostFixture $ab 'post-baseline' $false)},
        @{argv='--verify-post-split,post-aa,post-baseline';rows=@(New-PostFixture $aa 'post-baseline' $true)},
        @{argv='--verify-post-split,post-aa,post-aa-split';rows=@(New-PostFixture $aa 'post-aa-split' $true)},
        @{argv='--profile-post-split,post-aa,post-aa-split';rows=@(New-PostFixture $aa 'post-aa-split' $false)}
    )
    $stageBank=@([pscustomobject]@{key='image';width=3840;height=2160;components=@('r','g','b','w')},
                 [pscustomobject]@{key='normal';width=3840;height=2160;components=@('x','y','z')})
    $ab | Add-Member -NotePropertyName witness_stages -NotePropertyValue @(0..12 | ForEach-Object {
        $stage=if($_ -eq 0) { 'primary' } else { "stage_$_" }
        $instruction=if($_ -eq 12) { 676 } else { 636+$_ }
        [pscustomobject]@{stage=$stage;instruction=$instruction;banks=$stageBank}
    })
    $aa | Add-Member -NotePropertyName witness_stages -NotePropertyValue @(0..19 | ForEach-Object {
        $stage=if($_ -eq 0) { 'primary' } else { "stage_$_" }
        [pscustomobject]@{stage=$stage;instruction=(561+$_);banks=$stageBank}
    })
    $right=@(New-PostFixture $ab 'post-ab-split' $true)
    $right[-1]=$right[-1].Replace(('2'*64),('6'*64))
    $right[-4]=$right[-4].Replace(('2'*64),('6'*64))
    $paired=@((New-PostFixture $ab 'post-baseline' $true) -cmatch '^NW21_DIAGNOSTIC_VARIANT=') +
        @($right -cmatch '^NW21_(DIAGNOSTIC_VARIANT|SHADER_DELTA)=') +
        @('NW21_POST_STAGE_ADAPTER=mode:post-baseline vendor:10DE device:2C05 driver:32.0.16.1088 software:0',
          'NW21_POST_STAGE_ADAPTER=mode:post-ab-split vendor:10DE device:2C05 driver:32.0.16.1088 software:0')
    $raw=$paired+@($ab.witness_stages | ForEach-Object {"NW21_POST_STAGE_CHECK=stage:$($_.stage) instruction:$($_.instruction) exact:1"})+
        @('NW21_POST_STAGE_RESULT=cue:post-ab tick:7273384 scope:raw stage:raw_ladder_exact instruction:676 passed:13 exact:1')
    $display=$paired+@($native.Replace('tick:0','tick:7273384'),$native.Replace('tick:0','tick:7273384'))+@('NW21_POST_STAGE_CHECK=stage:display_rgba8 instruction:677 exact:0',
        'NW21_POST_STAGE_COMPONENT=bank:display component:r count:7 nonfinite:0 x:127 y:19 ordinary:000000af split:000000ae max_ulp:1',
        'NW21_POST_STAGE_COMPONENT=bank:display component:g count:0 nonfinite:0 x:-1 y:-1 ordinary:00000000 split:00000000 max_ulp:0',
        'NW21_POST_STAGE_COMPONENT=bank:display component:b count:0 nonfinite:0 x:-1 y:-1 ordinary:00000000 split:00000000 max_ulp:0',
        'NW21_POST_STAGE_COMPONENT=bank:display component:a count:0 nonfinite:0 x:-1 y:-1 ordinary:00000000 split:00000000 max_ulp:0',
        'NW21_POST_STAGE_RESULT=cue:post-ab tick:7273384 scope:display stage:display_rgba8 instruction:677 passed:0 exact:0')
    $post+=@(
        @{argv='--verify-post-split,post-ab,post-baseline';rows=@(New-PostFixture $ab 'post-baseline' $true)},
        @{argv='--verify-post-split,post-ab,post-ab-split';rows=$right},
        @{argv='--probe-post-split-stages,post-ab,--hardware';rows=$raw},
        @{argv='--compare-post-split-display,post-ab';rows=$display}
    )
    $gpu=[pscustomobject]@{vendor='10DE';device='2C05';driver='32.0.16.1088'}
    $cueAb=(($ab | ConvertTo-Json -Depth 12) | ConvertFrom-Json)
    Assert-PostSplitWitnessIdentity $display 'post-ab' $cueAb $sha $gpu
    $badIdentity=$display -creplace 'device:2C05','device:2C04'
    try {
        Assert-PostSplitWitnessIdentity $badIdentity 'post-ab' $cueAb $sha $gpu
        throw 'Wrong device accepted for paired stage witness'
    } catch { if($_.Exception.Message -notlike '*adapter or driver mismatch*') { throw } }
    $badIdentity=$display -creplace ('from:'+('a'*64)), ('from:'+('5'*64))
    try {
        Assert-PostSplitWitnessIdentity $badIdentity 'post-ab' $cueAb $sha $gpu
        throw 'Wrong DXIL accepted for paired stage witness'
    } catch { if($_.Exception.Message -notlike '*incorrect DXIL identity*') { throw } }
    $badRaw=$raw -creplace 'stage:stage_9 instruction:645','stage:wrong_stage instruction:645'
    try {
        $null=Add-PostSplitWitness $badRaw 'post-ab' $ab 'raw'
        throw 'Unexpected raw stage accepted for paired stage witness'
    } catch { if($_.Exception.Message -notlike '*stage check order*') { throw } }
    $localized=$paired+@('NW21_POST_STAGE_CHECK=stage:primary instruction:636 exact:0',
        'NW21_POST_STAGE_COMPONENT=bank:image component:r count:7 nonfinite:10 x:1 y:2 ordinary:3f000001 split:3f000002 max_ulp:1')
    foreach($bank in $stageBank) {
        foreach($component in $bank.components) {
            if($bank.key -eq 'image' -and $component -eq 'r') { continue }
            $localized+="NW21_POST_STAGE_COMPONENT=bank:$($bank.key) component:$component count:0 nonfinite:0 x:-1 y:-1 ordinary:00000000 split:00000000 max_ulp:0"
        }
    }
    $localized+='NW21_POST_STAGE_RESULT=cue:post-ab tick:7273384 scope:raw stage:primary instruction:636 passed:0 exact:0'
    $summary.Clear()
    if((Add-PostSplitWitness $localized 'post-ab' $ab 'raw') -or $summary.Count -ne 8 -or
       $summary[0].nonfinite -ne 10 -or $summary[0].ordinary_bits -cne '3f000001') {
        throw 'First localized primary mismatch was not carried into owner summary'
    }
    $invalidCoordinate=$localized -creplace 'x:1 y:2','x:3840 y:2'
    try {
        $null=Add-PostSplitWitness $invalidCoordinate 'post-ab' $ab 'raw'
        throw 'Out-of-bank coordinates accepted for paired stage witness'
    } catch { if($_.Exception.Message -notlike '*counts, coordinates or words*') { throw } }
    $summary.Clear()
    $hashRows=$post[2].rows.Clone()
    $mismatch=$hashRows.Clone()
    $mismatch[-1]=$mismatch[-1].Replace(('2'*64),('a'*64))
    if(Add-PostSplitParity $mismatch $mismatch 'post-aa' $aa) { throw 'Lost post-cue re-entry parity gate' }
    $bad=$post[4].rows.Clone()
    $bad[8]=$bad[8].Replace(',post_handoff,',',post_shade,')
    try {
        $null=Add-PostSplitTimings $bad 'tampered order' $aa $true
        throw 'Out-of-order phases were accepted'
    } catch { if($_.Exception.Message -notlike '*invalid GPU timestamp or stage order*') { throw } }
    $probeDir=Join-Path $temp 'post-split-collector'
    $null=New-Item -ItemType Directory -Path $probeDir
    $postScript=Join-Path $probeDir 'run-nw21-probes.ps1'
    $postExe=Join-Path $probeDir 'nw_cube_probe_2160p.exe'
    Copy-Item -LiteralPath $source -Destination $postScript
    $switch=foreach($item in $post) {
        'case "'+$item.argv+'":'
        $item.rows | ForEach-Object { 'Console.WriteLine(@"'+$_.Replace('"','""')+'");' }
        'return 0;'
    }
    $entry=@"
using System;
public static class PostSplitFixture {
    public static int Main(string[] args) {
        switch (String.Join(",", args)) {
        $($switch -join [Environment]::NewLine)
        default: return 23;
        }
    }
}
"@
    Add-Type -TypeDefinition $entry -OutputAssembly $postExe -OutputType ConsoleApplication
    @{schema=1;pr=70;pr_head=('c'*40);scope='post_split_diagnosis';script_sha256=(Get-NW21Sha256 $postScript);
        profiles=@{'2160p'=@{probe_exe_sha256=(Get-NW21Sha256 $postExe);production_nwp_sha256=$sha}};
        post_probe=@{ordinary_package_sha256=$sha;cues=@{'post-aa'=$aa;'post-ab'=$ab}}} |
        ConvertTo-Json -Depth 9 | Set-Content -LiteralPath (Join-Path $probeDir 'build-receipt.json') -Encoding ASCII
    $out=Join-Path $temp 'post.out'
    $err=Join-Path $temp 'post.err'
    $collect=Start-NW21ProbeChild $exe @('-NoProfile','-ExecutionPolicy','Bypass','-File','run-nw21-probes.ps1') $probeDir $out $err
    try {
        if((Complete-NW21ProbeChild $collect 30000 'post split owner command') -ne 0) {
            throw "Post split collector returned an error: $([IO.File]::ReadAllText($err))"
        }
    } finally { Stop-NW21ProbeChild $collect }
    $zips=@(Get-ChildItem -LiteralPath $probeDir -Filter 'nw21-result-*.zip')
    if($zips.Count -ne 1 -or $zips[0].Length -ge 131072) { throw 'Expected one compact post split result archive' }
    $archive=[IO.Compression.ZipFile]::OpenRead($zips[0].FullName)
    try {
        $entries=@($archive.Entries | ForEach-Object FullName | Sort-Object)
        $wanted=@('build-receipt.json','summary.json')
        foreach($case in @('post-aa-ordinary','post-ab-ordinary','post-aa-parity-ordinary','post-aa-parity-split','post-aa-phase-timing')) {
            $wanted+=@("$case.log","$case.stderr.log")
        }
        if(($entries -join ',') -cne (($wanted | Sort-Object) -join ',')) { throw 'Unexpected post split child or output file' }
        $reader=[IO.StreamReader]::new($archive.GetEntry('summary.json').Open())
        try { $received=$reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        $gates=@($received | Where-Object kind -ceq 'post_split_dominance')
        $phases=@($received | Where-Object { $_.kind -ceq 'post_split_gpu_ms' -and $_.stage -cmatch '^post_' })
        if($received[-1].scope -cne 'post_split_diagnosis' -or -not $received[-1].success -or
           $gates.Count -ne 2 -or -not $gates[0].run_split -or $gates[1].run_split -or
           $phases.Count -ne 3 -or $phases[0].median_ms -ne 21 -or $phases[1].median_ms -ne 2.5 -or
           $phases[2].median_ms -ne 12 -or @($phases | Where-Object count -ne 7).Count) {
            throw 'Post split owner command did not report only parity-gated direct phase measurements'
        }
    } finally { $archive.Dispose() }
    $stageDir=Join-Path $temp 'post-stage-collector'
    $null=New-Item -ItemType Directory -Path $stageDir
    Copy-Item -LiteralPath $postExe,$postScript -Destination $stageDir
    $prior=@{head='4647482c0603bcc59b5104fd304b7ca99f00f32e';package_sha256=$sha;artifact_id=15784927861;gpu=$gpu;
        cues=@{'post-aa'=@{tick=$aa.tick;frame_ms=58.70592;primary_ms=49.309152;share=0.840;primary_shader=148};
               'post-ab'=@{tick=$ab.tick;frame_ms=55.650144;primary_ms=51.426048;share=0.924;primary_shader=169}}}
    @{schema=1;pr=70;pr_head=('c'*40);scope='post_split_stage_diagnosis';script_sha256=(Get-NW21Sha256 $postScript);
        profiles=@{'2160p'=@{probe_exe_sha256=(Get-NW21Sha256 $postExe);production_nwp_sha256=$sha}};
        previous_ordinary=$prior;post_probe=@{ordinary_package_sha256=$sha;cues=@{'post-aa'=$aa;'post-ab'=$ab}}} |
        ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $stageDir 'build-receipt.json') -Encoding ASCII
    $out=Join-Path $temp 'post-stage.out'
    $err=Join-Path $temp 'post-stage.err'
    $collect=Start-NW21ProbeChild $exe @('-NoProfile','-ExecutionPolicy','Bypass','-File','run-nw21-probes.ps1') $stageDir $out $err
    try {
        if((Complete-NW21ProbeChild $collect 30000 'post stage owner command') -ne 0) {
            throw "Post stage collector returned an error: $([IO.File]::ReadAllText($err))"
        }
    } finally { Stop-NW21ProbeChild $collect }
    $zips=@(Get-ChildItem -LiteralPath $stageDir -Filter 'nw21-result-*.zip')
    if($zips.Count -ne 1 -or $zips[0].Length -ge 131072) { throw 'Expected one compact post stage result archive' }
    $archive=[IO.Compression.ZipFile]::OpenRead($zips[0].FullName)
    try {
        $entries=@($archive.Entries | ForEach-Object FullName | Sort-Object)
        $wanted=@('build-receipt.json','summary.json')
        foreach($case in @('post-aa-parity-ordinary','post-aa-parity-split','post-aa-phase-timing','post-ab-parity-ordinary',
                           'post-ab-parity-split','post-ab-raw-witness','post-ab-display-witness')) {
            $wanted+=@("$case.log","$case.stderr.log")
        }
        if(($entries -join ',') -cne (($wanted | Sort-Object) -join ',')) { throw 'Unexpected post stage child or output file' }
        $reader=[IO.StreamReader]::new($archive.GetEntry('summary.json').Open())
        try { $received=$reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        $baselines=@($received | Where-Object kind -ceq 'post_split_prior_ordinary')
        $phases=@($received | Where-Object { $_.kind -ceq 'post_split_gpu_ms' -and $_.stage -cmatch '^post_' })
        $witnesses=@($received | Where-Object kind -ceq 'post_split_witness')
        $channels=@($received | Where-Object kind -ceq 'post_split_witness_component')
        if($received[-1].scope -cne 'post_split_stage_diagnosis' -or -not $received[-1].success -or
           $baselines.Count -ne 2 -or $baselines[0].measured_in_this_run -or $baselines[1].measured_in_this_run -or
           $baselines[0].frame_median_ms -ne 58.70592 -or $baselines[1].primary_median_ms -ne 51.426048 -or
           $phases.Count -ne 3 -or @($phases | Where-Object case -ne 'post-aa-phase-timing').Count -or
           $witnesses.Count -ne 2 -or -not $witnesses[0].exact -or $witnesses[1].exact -or
           $channels.Count -ne 4 -or $channels[0].x -ne 127 -or $channels[0].ordinary_bits -cne '000000af') {
            throw 'Post stage owner command lost retained timing, parity gating or first-divergence receipts'
        }
    } finally { $archive.Dispose() }
    # Same owner entry point for Diagnostics 11; no old ordinary timer or
    # frame dump can run against this fixture's bounded command inventory.
    $oldSha=$sha
    $sha='cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af'
    $native=$native.Replace($oldSha,$sha)
    $prior.package_sha256=$sha
    foreach($key in @('post-aa','post-ab')) {
        $q=if($key -ceq 'post-aa') { $aa } else { $ab }
        $spec=Get-PostTapSpec $key
        $q.variants=@{}
        $q.variants["${key}-split:$($spec.primary)"]=@{ordinary=$spec.fused;replacement=$spec.trace}
        $q.variants["${key}-split:1"]=@{ordinary=$spec.spare;replacement=$spec.shade}
        $q.variants["${key}-fused-tap:$($spec.primary)"]=@{ordinary=$spec.fused;replacement=('a'*64)}
        $q.variants["${key}-split-tap:$($spec.primary)"]=@{ordinary=$spec.fused;replacement=('b'*64)}
        $q.variants["${key}-split-tap:1"]=@{ordinary=$spec.spare;replacement=('c'*64)}
        if($key -ceq 'post-aa') {
            $q.variants["${key}-fused-arith:$($spec.primary)"]=@{ordinary=$spec.fused;replacement=('d'*64)}
            $q.variants["${key}-split-arith:1"]=@{ordinary=$spec.spare;replacement=('e'*64)}
        }
        $q | Add-Member -NotePropertyName tap -NotePropertyValue @{
            source_head='3cd74b433ba136e137260b60649f6c52b2f7b3b9';source_artifact_id=15788088876;tap_buffer=7;
            begin=132710768;end=(132710768+1152*$spec.pixels.Count);stride=384;magic='4e573231';abi=1;words=96;
            fields=@(Get-PostTapFieldNames);
            roles=@('fused','producer','consumer');consumer_reconstruction=@('ray','projection');
            unrepresented_consumer_inputs=@('hit_distance');pinned_split=@{'1'=$spec.shade;([string]$spec.primary)=$spec.trace};
            witnesses=@($spec.pixels | ForEach-Object {
                @{x=$_.x;y=$_.y;component=@('r','g','b','depth','nx','ny','nz')[$_.channel];ordinary=$_.old_fused;split=$_.old_split}
            })
        }
    }
    function New-TapFixture([string]$Key,$Cue,[bool]$Refuse,[bool]$Arithmetic,[bool]$OriginalMissing=$false) {
        $spec=Get-PostTapSpec $Key
        $modes=@('post-baseline',"$Key-split")
        if(-not $OriginalMissing) { $modes+=@("$Key-fused-tap","$Key-split-tap") }
        if($Arithmetic) { $modes+=@("$Key-fused-arith","$Key-split-arith") }
        foreach($mode in $modes) { Get-PostTapVariantRows $Key $Cue $spec $sha $mode }
        'NW21_POST_TAP_ADAPTER=scope:hardware vendor:10DE device:2C05 driver:32.0.16.1088'
        for($i=0;$i -lt $spec.pixels.Count;$i++) {
            $site=$spec.pixels[$i]
            $xy="x:$($site.x) y:$($site.y)"
            $fused=@('3f800000')*7;$split=$fused.Clone()
            if(-not $OriginalMissing) { $fused[$site.channel]=$site.old_fused;$split[$site.channel]=$site.old_split }
            "NW21_POST_TAP_WITNESS=cue:$Key tick:$($Cue.tick) $xy fused:$($fused -join ',') split:$($split -join ',')"
            if($OriginalMissing) { continue }
            $replayed=$split.Clone()
            if($Refuse) { $replayed[2]='3f800001' }
            "NW21_POST_TAP_REPLAY=tier:inputs $xy fused:$($fused -join ',') split:$($replayed -join ',')"
            if($Arithmetic) { "NW21_POST_TAP_REPLAY=tier:arithmetic $xy fused:$($fused -join ',') split:$($split -join ',')" }
            if($Refuse) { continue }
            "NW21_POST_TAP_PACKET=$xy words:$((@('3f800000')*8) -join ',')"
            $tiers=if($Arithmetic) { @('inputs','arithmetic') } else { @('inputs') }
            foreach($tier in $tiers) {
                $roles=if($tier -ceq 'inputs') { @('fused','producer','consumer') } else { @('fused','consumer') }
                foreach($role in $roles) {
                    $roleId=@{fused=0;producer=1;consumer=2}[$role]
                    $words=@('4e573231','00000001',('{0:x8}' -f $roleId),('{0:x8}' -f $i),
                        ('{0:x8}' -f $site.x),('{0:x8}' -f $site.y),'00000001',('{0:x8}' -f [int]($tier -ceq 'arithmetic')))
                    $words+=@('00000000')*88
                    "NW21_POST_TAP_RECORD=tier:$tier $xy role:$role words:$($words -join ',')"
                }
            }
        }
        $inputStatus=if($Refuse -or $OriginalMissing) { 'refused' } else { 'accepted' }
        $inputReason=if($OriginalMissing) { 'original_witness_mismatch' } elseif($Refuse) { 'output_observer_effect' } else { 'qualified' }
        $original=if($OriginalMissing) { 'not_reproduced' } else { 'matched' }
        $arithStatus=if($Arithmetic) { 'accepted' } else { 'not_applicable' }
        $arithReason=if($Arithmetic) { 'qualified' } elseif($Refuse -or $OriginalMissing) { 'inputs_refused' } else { 'not_aa' }
        "NW21_POST_TAP_GATE=tier:inputs status:$inputStatus reason:$inputReason"
        "NW21_POST_TAP_GATE=tier:arithmetic status:$arithStatus reason:$arithReason"
        "NW21_POST_TAP_RESULT=cue:$Key tick:$($Cue.tick) scope:hardware original_witness:$original inputs:$inputStatus arithmetic:$arithStatus"
    }
    $tapAb=$ab | ConvertTo-Json -Depth 12 | ConvertFrom-Json
    $tapAa=$aa | ConvertTo-Json -Depth 12 | ConvertFrom-Json
    $tapRows=@(New-TapFixture 'post-ab' $tapAb $false $false)
    $tapRefused=@(New-TapFixture 'post-ab' $tapAb $true $false)
    $tapArithmetic=@(New-TapFixture 'post-aa' $tapAa $false $true)
    $tapOriginalMissing=@(New-TapFixture 'post-ab' $tapAb $false $false $true)
    $summary.Clear()
    Add-PostTapWitness $tapRefused 'post-ab' $tapAb $sha
    if($summary[-1].inputs -cne 'refused' -or $summary[-1].inputs_reason -cne 'output_observer_effect' -or
       @($summary | Where-Object kind -cin @('post_tap_record','post_tap_packet')).Count -ne 0) {
        throw 'Primary-tap observer effect was not explicitly refused'
    }
    $summary.Clear()
    Add-PostTapWitness $tapOriginalMissing 'post-ab' $tapAb $sha
    if($summary[-1].original_witness -cne 'not_reproduced' -or $summary[-1].inputs -cne 'refused' -or
       @($summary | Where-Object kind -cin @('post_tap_replay','post_tap_record','post_tap_packet')).Count -ne 0) {
        throw 'Missing original tap witness was not refused before instrumented inputs'
    }
    $summary.Clear()
    Add-PostTapWitness $tapArithmetic 'post-aa' $tapAa $sha
    if($summary[-1].arithmetic -cne 'accepted' -or
       @($summary | Where-Object { $_.kind -ceq 'post_tap_record' -and $_.tier -ceq 'arithmetic' }).Count -ne 2) {
        throw 'Independent AA arithmetic replay gate was not collected'
    }
    foreach($bad in @(
        @{rows=@($tapRows -creplace 'driver:32\.0\.16\.1088','driver:32.0.16.9999');message='*recorded RTX adapter*'},
        @{rows=@($tapRows -creplace ('to:'+('b'*64)),('to:'+('f'*64)));message='*stale tap variant*'},
        @{rows=@($tapRows -cnotmatch '^NW21_POST_TAP_PACKET=x:1251');message='*incomplete tap evidence*'},
        @{rows=@($tapRows -creplace 'words:4e573231','words:4e573230');message='*stale GPU tap record*'},
        @{rows=@($tapRows | ForEach-Object { if($_ -cmatch '^NW21_POST_TAP_REPLAY=') {
            $_.Replace(' split:3f800000',' split:40800000')
        } else { $_ } });message='*changed the pinned seven-word*'}
    )) {
        try { Add-PostTapWitness $bad.rows 'post-ab' $tapAb $sha; throw 'Tampered primary tap was accepted' }
        catch { if($_.Exception.Message -notlike $bad.message) { throw } }
    }
    $tapRight=@(New-PostFixture $ab 'post-ab-split' $true)
    $tapRight[-1]=$tapRight[-1].Replace(('2'*64),('6'*64))
    $tapRight[-4]=$tapRight[-4].Replace(('2'*64),('6'*64))
    $tapPost=@(
        @{argv='--verify-post-split,post-aa,post-baseline';rows=@(New-PostFixture $aa 'post-baseline' $true)},
        @{argv='--verify-post-split,post-aa,post-aa-split';rows=@(New-PostFixture $aa 'post-aa-split' $true)},
        @{argv='--profile-post-split,post-aa,post-aa-split';rows=@(New-PostFixture $aa 'post-aa-split' $false)},
        @{argv='--verify-post-split,post-ab,post-baseline';rows=@(New-PostFixture $ab 'post-baseline' $true)},
        @{argv='--verify-post-split,post-ab,post-ab-split';rows=$tapRight},
        @{argv='--probe-post-primary-taps,post-ab,--hardware';rows=$tapRows}
    )
    $tapDir=Join-Path $temp 'post-primary-tap-collector'
    $null=New-Item -ItemType Directory -Path $tapDir
    $tapScript=Join-Path $tapDir 'run-nw21-probes.ps1'
    $tapExe=Join-Path $tapDir 'nw_cube_probe_2160p.exe'
    Copy-Item -LiteralPath $source -Destination $tapScript
    $tapSwitch=foreach($item in $tapPost) {
        'case "'+$item.argv+'":'
        $item.rows | ForEach-Object { 'Console.WriteLine(@"'+$_.Replace('"','""')+'");' }
        'return 0;'
    }
    $tapEntry=@"
using System;
public static class PostPrimaryTapFixture {
    public static int Main(string[] args) {
        switch (String.Join(",", args)) {
        $($tapSwitch -join [Environment]::NewLine)
        default: return 23;
        }
    }
}
"@
    Add-Type -TypeDefinition $tapEntry -OutputAssembly $tapExe -OutputType ConsoleApplication
    @{schema=1;pr=70;pr_head=('d'*40);scope='post_primary_tap_diagnosis';script_sha256=(Get-NW21Sha256 $tapScript);
        profiles=@{'2160p'=@{probe_exe_sha256=(Get-NW21Sha256 $tapExe);production_nwp_sha256=$sha}};
        previous_ordinary=$prior;post_probe=@{ordinary_package_sha256=$sha;cues=@{'post-aa'=$aa;'post-ab'=$ab}}} |
        ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $tapDir 'build-receipt.json') -Encoding ASCII
    $out=Join-Path $temp 'post-tap.out'
    $err=Join-Path $temp 'post-tap.err'
    $collect=Start-NW21ProbeChild $exe @('-NoProfile','-ExecutionPolicy','Bypass','-File','run-nw21-probes.ps1') $tapDir $out $err
    try {
        if((Complete-NW21ProbeChild $collect 30000 'post tap owner command') -ne 0) {
            throw "Post tap collector returned an error: $([IO.File]::ReadAllText($err))"
        }
    } finally { Stop-NW21ProbeChild $collect }
    $zips=@(Get-ChildItem -LiteralPath $tapDir -Filter 'nw21-result-*.zip')
    if($zips.Count -ne 1 -or $zips[0].Length -ge 131072) { throw 'Expected one compact primary tap result archive' }
    $archive=[IO.Compression.ZipFile]::OpenRead($zips[0].FullName)
    try {
        $entries=@($archive.Entries | ForEach-Object FullName | Sort-Object)
        $wanted=@('build-receipt.json','summary.json')
        foreach($case in @('post-aa-parity-ordinary','post-aa-parity-split','post-aa-phase-timing','post-ab-parity-ordinary',
                           'post-ab-parity-split','post-ab-primary-taps')) {
            $wanted+=@("$case.log","$case.stderr.log")
        }
        if(($entries -join ',') -cne (($wanted | Sort-Object) -join ',')) { throw 'Unexpected primary tap child or output file' }
        $reader=[IO.StreamReader]::new($archive.GetEntry('summary.json').Open())
        try { $received=$reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        $baselines=@($received | Where-Object kind -ceq 'post_split_prior_ordinary')
        $phases=@($received | Where-Object { $_.kind -ceq 'post_split_gpu_ms' -and $_.stage -cmatch '^post_' })
        $taps=@($received | Where-Object kind -ceq 'post_tap_result')
        $records=@($received | Where-Object kind -ceq 'post_tap_record')
        if($received[-1].scope -cne 'post_primary_tap_diagnosis' -or -not $received[-1].success -or
           $baselines.Count -ne 2 -or @($baselines | Where-Object measured_in_this_run).Count -ne 0 -or
           $phases.Count -ne 3 -or @($phases | Where-Object case -ne 'post-aa-phase-timing').Count -ne 0 -or
           $taps.Count -ne 1 -or $taps[0].cue -cne 'post-ab' -or $taps[0].inputs -cne 'accepted' -or
           $records.Count -ne 6 -or $records[0].words.Count -ne 96 -or
           @($received | Where-Object kind -ceq 'post_tap_packet').Count -ne 2) {
            throw 'Primary tap owner command lost retained timing, final parity gate, or authenticated tap receipts'
        }
    } finally { $archive.Dispose() }
    $packetKey='post-ab';$packetSpec=Get-PostTapSpec $packetKey
    $packetCue=$tapAb | ConvertTo-Json -Depth 12 | ConvertFrom-Json
    $packetCue.variants=[pscustomobject]@{
        'post-ab-split:1'=$tapAb.variants.'post-ab-split:1'
        'post-ab-split:169'=$tapAb.variants.'post-ab-split:169'
    }
    $packetCue | Add-Member -NotePropertyName packet_witness -NotePropertyValue @{
        source_head='0fcd741eeecc5a5010373a04d1e32d16c0c5409c';source_artifact_id=15818238930;
        tick=7273384;pixel=@(8,2);resource=2;byte_offset=123020;producer_shader=169;producer_dxil=$packetSpec.trace;
        fused_depth='409484c8';split_depth='409484c7';normal_witness=@{
            x=1251;y=133;component='nx';fused='beb51c2a';split='3f6c2739'}
    }
    function New-ABPacketFixture([bool]$Refuse,[string]$Stored='409484c7') {
        Get-PostTapVariantRows $packetKey $packetCue $packetSpec $sha 'post-baseline'
        Get-PostTapVariantRows $packetKey $packetCue $packetSpec $sha 'post-ab-split'
        'NW21_POST_PACKET_ADAPTER=scope:hardware vendor:10DE device:2C05 driver:32.0.16.1088'
        foreach($site in $packetSpec.pixels) {
            $fused=@('3f800000')*7
            $fused[$site.channel]=$site.old_fused
            $before=$fused.Clone();$before[$site.channel]=$site.old_split
            $after=$before.Clone()
            if($Refuse -and $site.x -eq 8) { $after[3]='409484c9' }
            "NW21_POST_PACKET_WITNESS=x:$($site.x) y:$($site.y) fused:$($fused -join ',') split_before:$($before -join ',') split_after:$($after -join ',')"
        }
        if($Refuse) {
            'NW21_POST_PACKET_RESULT=cue:post-ab tick:7273384 scope:hardware original_witness:not_reproduced status:refused reason:split_control_changed'
            return
        }
        $raw="3f800000,3f800000,3f800000,$Stored,00000000,3f800000,00000000,00000000"
        "NW21_POST_PACKET_BOUNDARY=x:8 y:2 first:$raw second:$raw"
        "NW21_POST_PACKET_DEPTH=x:8 y:2 before:$Stored repeat:$Stored"
        'NW21_POST_PACKET_RESULT=cue:post-ab tick:7273384 scope:hardware original_witness:matched status:accepted reason:qualified'
    }
    $acceptedPacket=@(New-ABPacketFixture $false)
    $refusedPacket=@(New-ABPacketFixture $true)
    $summary.Clear()
    Add-PostABPacketWitness @(New-ABPacketFixture $false '409484c8') $packetCue $sha
    $packet=@($summary | Where-Object kind -ceq 'post_ab_packet_depth')
    if($packet.Count -ne 1 -or -not $packet[0].matches_fused -or $packet[0].matches_split -or $summary[-1].status -cne 'accepted') {
        throw 'A valid but different stored depth must be reported rather than rejected'
    }
    foreach($bad in @(
        @{rows=@($acceptedPacket -creplace 'repeat:409484c7','repeat:409484c8');message='*does not match the repeated*'},
        @{rows=@($acceptedPacket -creplace 'second:3f800000','second:3f800001');message='*not bit-exact*'},
        @{rows=@($acceptedPacket -creplace 'driver:32\.0\.16\.1088','driver:32.0.16.9999');message='*original hardware controls*'},
        @{rows=@($acceptedPacket -creplace ('to:'+$packetSpec.trace),('to:'+('f'*64)));message='*stale tap variant*'},
        @{rows=@($refusedPacket[0..($refusedPacket.Count-2)])+@('NW21_POST_PACKET_DEPTH=x:8 y:2 before:409484c8 repeat:409484c8',$refusedPacket[-1]);message='*unqualified boundary*'}
    )) {
        try { Add-PostABPacketWitness $bad.rows $packetCue $sha; throw 'Tampered AB packet receipt was accepted' }
        catch { if($_.Exception.Message -notlike $bad.message) { throw } }
    }
    foreach($packetCase in @('accepted','refused')) {
        $packetDir=Join-Path $temp "post-ab-packet-$packetCase"
        $null=New-Item -ItemType Directory -Path $packetDir
        $packetScript=Join-Path $packetDir 'run-nw21-probes.ps1'
        $packetExe=Join-Path $packetDir 'nw_cube_probe_2160p.exe'
        Copy-Item -LiteralPath $source -Destination $packetScript
        $packetRight=@(New-PostFixture $ab 'post-ab-split' $true)
        if($packetCase -ceq 'accepted') {
            $packetRight[-1]=$packetRight[-1].Replace(('2'*64),('6'*64))
            $packetRight[-4]=$packetRight[-4].Replace(('2'*64),('6'*64))
        }
        $packetPost=@(
            @{argv='--verify-post-split,post-ab,post-baseline';rows=@(New-PostFixture $ab 'post-baseline' $true)},
            @{argv='--verify-post-split,post-ab,post-ab-split';rows=$packetRight},
            @{argv='--probe-post-ab-packet,--hardware';rows=$(if($packetCase -ceq 'accepted') { $acceptedPacket } else { $refusedPacket })}
        )
        $packetSwitch=foreach($item in $packetPost) {
            'case "'+$item.argv+'":'
            $item.rows | ForEach-Object { 'Console.WriteLine(@"'+$_.Replace('"','""')+'");' }
            'return 0;'
        }
        $packetEntry=@"
using System;
public static class PostABPacketFixture_${packetCase} {
    public static int Main(string[] args) {
        switch (String.Join(",", args)) {
        $($packetSwitch -join [Environment]::NewLine)
        default: return 23;
        }
    }
}
"@
        Add-Type -TypeDefinition $packetEntry -OutputAssembly $packetExe -OutputType ConsoleApplication
        @{schema=1;pr=70;pr_head=('e'*40);scope='post_ab_packet_diagnosis';script_sha256=(Get-NW21Sha256 $packetScript);
            profiles=@{'2160p'=@{probe_exe_sha256=(Get-NW21Sha256 $packetExe);production_nwp_sha256=$sha}};
            previous_ordinary=$prior;post_probe=@{ordinary_package_sha256=$sha;cues=@{'post-ab'=$packetCue}}} |
            ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $packetDir 'build-receipt.json') -Encoding ASCII
        $out=Join-Path $temp "post-ab-packet-$packetCase.out"
        $err=Join-Path $temp "post-ab-packet-$packetCase.err"
        $collect=Start-NW21ProbeChild $exe @('-NoProfile','-ExecutionPolicy','Bypass','-File','run-nw21-probes.ps1') $packetDir $out $err
        try {
            if((Complete-NW21ProbeChild $collect 30000 "post AB packet $packetCase owner command") -ne 0) {
                throw "AB packet collector returned an error: $([IO.File]::ReadAllText($err))"
            }
        } finally { Stop-NW21ProbeChild $collect }
        $zips=@(Get-ChildItem -LiteralPath $packetDir -Filter 'nw21-result-*.zip')
        if($zips.Count -ne 1 -or $zips[0].Length -ge 65536) { throw 'Expected one compact AB packet result archive' }
        $archive=[IO.Compression.ZipFile]::OpenRead($zips[0].FullName)
        try {
            $entries=@($archive.Entries | ForEach-Object FullName | Sort-Object)
            $wanted=@('build-receipt.json','summary.json')
            foreach($case in @('post-ab-parity-ordinary','post-ab-parity-split','post-ab-producer-packet')) {
                $wanted+=@("$case.log","$case.stderr.log")
            }
            if(($entries -join ',') -cne (($wanted | Sort-Object) -join ',')) { throw 'Unexpected AB packet child or output file' }
            $reader=[IO.StreamReader]::new($archive.GetEntry('summary.json').Open())
            try { $received=$reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
            $t=@($received | Where-Object kind -ceq 'post_split_not_timed')
            $d=@($received | Where-Object kind -ceq 'post_ab_packet_depth')
            $result=@($received | Where-Object kind -ceq 'post_ab_packet_result')
            if($received[-1].scope -cne 'post_ab_packet_diagnosis' -or -not $received[-1].success -or
               @($received | Where-Object kind -ceq 'post_split_parity').Count -ne 6 -or
               @($received | Where-Object kind -ceq 'post_split_prior_ordinary').Count -ne 1 -or
               @($received | Where-Object kind -ceq 'post_split_gpu_ms').Count -ne 0 -or
               $t.Count -ne 1 -or $t[0].full_display_and_reentry_parity -ne ($packetCase -ceq 'refused') -or
               $d.Count -ne [int]($packetCase -ceq 'accepted') -or $result.Count -ne 1 -or $result[0].status -cne $packetCase) {
                throw 'AB packet owner command omitted exact parity, retained timing, or independently qualified packet evidence'
            }
        } finally { $archive.Dispose() }
    }
    $rowCue=[ordered]@{
        index=10;tick=7273384;sequence=@(7076586,7076587,7273384,7734874,7734875,7273384);
        primary=@{instruction=636;shader=169};present=677;
        dispatches=@(foreach($op in @('632/170','634/171','636/169','639/172','642/173','645/174','648/175',
                                      '651/176','654/177','657/178','660/179','663/180','666/181','669/182','676/228')) {
            $pair=$op.Split('/');@{instruction=[int]$pair[0];shader=[int]$pair[1]}
        });
        variants=@{'post-ab-row:169'=@{
            ordinary='91ae516a0ce67441837192810fd970711f6cf704a8194d3957da7b4c94b32264';
            replacement=('7'*64)
        }}
    }
    function ConvertFrom-ABRowFixtureReceipt([string]$Json) {
        # Windows PowerShell 5.1 may put the entire decoded array on the
        # pipeline as one object; PowerShell 7 enumerates it by default.
        # Assign the decoder result first and enumerate that value ourselves.
        $decoded=ConvertFrom-Json -InputObject $Json
        $parity=[System.Collections.Generic.List[object]]::new()
        $timings=[System.Collections.Generic.List[object]]::new()
        $comparisons=[System.Collections.Generic.List[object]]::new()
        $outcome=$null
        foreach($record in $decoded) {
            if($null -ne $outcome -or $record -isnot [pscustomobject] -or
               $null -eq $record.PSObject.Properties['kind'] -or $record.kind -isnot [string]) {
                throw 'Malformed AB row receipt record or row after its terminal outcome'
            }
            switch -CaseSensitive ($record.kind) {
                'post_ab_row_parity' { $parity.Add($record) }
                'post_ab_row_gpu_ms' { $timings.Add($record) }
                'post_ab_row_comparison' { $comparisons.Add($record) }
                'complete' { $outcome=$record }
                'failure' { $outcome=$record }
                default { throw 'Unexpected AB row receipt record kind' }
            }
        }
        if($null -eq $outcome) { throw 'Missing AB row receipt terminal outcome' }
        return [pscustomobject]@{parity=$parity.ToArray();timings=$timings.ToArray();
            comparisons=$comparisons.ToArray();outcome=$outcome}
    }
    # The actual child writes a JSON object on early refusal, and a JSON
    # array on successful runs or failures after the first evidence row.
    $single=ConvertFrom-ABRowFixtureReceipt '{"kind":"failure","detail":"fixture"}'
    $multi=ConvertFrom-ABRowFixtureReceipt '[{"kind":"post_ab_row_parity"},{"kind":"complete"}]'
    if($single.outcome.kind -cne 'failure' -or $single.parity.Count -ne 0 -or
       $multi.outcome.kind -cne 'complete' -or $multi.parity.Count -ne 1) {
        throw 'AB row receipt did not preserve JSON object and array shapes'
    }
    foreach($invalid in @('[]', '[{}]', '[{"kind":"unexpected"}]',
                           '[{"kind":"post_ab_row_parity"}]',
                           '[{"kind":"complete"},{"kind":"failure"}]')) {
        $rejected=$false
        try { $null=ConvertFrom-ABRowFixtureReceipt $invalid }
        catch { if($_.Exception.Message -notlike '*AB row receipt*') { throw }; $rejected=$true }
        if(-not $rejected) { throw 'Malformed AB row receipt was accepted' }
    }
    function New-ABRowFixture([bool]$Variant,[bool]$Parity,[string]$Defect) {
        $tick=$rowCue.tick
        $arm=if($Variant) { 'post-ab-row' } else { 'post-baseline' }
        "NW21_DIAGNOSTIC_VARIANT=$arm baseline_package_sha256:$sha modified_shaders:$([int]$Variant)"
        if($Variant) {
            $delta=$rowCue.variants.'post-ab-row:169'
            $slot=if($Defect -ceq 'wrong_shader') { 170 } else { 169 }
            "NW21_SHADER_DELTA=id:$slot from:$($delta.ordinary) to:$($delta.replacement)"
        }
        $first=if($Parity) { $rowCue.sequence[0] } else { $tick }
        $geometry=$native.Replace('tick:0',"tick:$first")
        if($Variant -and $Defect -ceq 'clipped') { $geometry=$geometry.Replace('monitor_contains_client:1','monitor_contains_client:0') }
        $geometry
        $driver=if($Variant -and $Defect -ceq 'wrong_driver') { '32.0.16.9999' } else { '32.0.16.1088' }
        "NW21_ADAPTER=vendor:10DE device:2C05 name:`"NVIDIA GeForce RTX 5070 Ti`" driver:$driver software:0 fixture:1"
        if($Parity) {
            for($ix=0;$ix -lt 6;$ix++) {
                $word=if($ix -eq 5) { '2' } else { ('01234'[$ix]).ToString() }
                if($Defect -ceq 'vacuous') { $word='2' }
                if($Defect -ceq 'reentry' -and $ix -eq 5) { $word='f' }
                if($Defect -ceq 'image_diff' -and $Variant -and $ix -in @(2,5)) { $word='f' }
                "NW21_POST_AB_ROW_HASH=index:$ix tick:$($rowCue.sequence[$ix]) rgba8_sha256:$($word*64)"
            }
            return
        }
        for($ix=0;$ix -lt 9;$ix++) {
            $start=1700000000000000000L+$ix*100000000L
            $span=if($Variant) { 48000000L } else { 64000000L }
            $finish=$start+$span
            "NW_GPU_STAGE_V1=$ix,$tick,frame,4294967295,0,$tick,$start,$finish,1000000000"
            $at=$start
            foreach($dispatch in $rowCue.dispatches) {
                $cost=if($dispatch.shader -ne 169) { 100000L } elseif($ix -lt 2) { 30000000L } elseif($Variant) { 36000000L } else { 48000000L }
                $stop=$at+$cost
                "NW_GPU_STAGE_V1=$ix,$tick,dispatch,$($dispatch.instruction),$($dispatch.shader),$tick,$at,$stop,1000000000"
                $at=$stop
            }
            foreach($stage in @('display_dispatch','display_copy')) {
                $stop=$at+10000L
                "NW_GPU_STAGE_V1=$ix,$tick,$stage,$($rowCue.present),0,$tick,$at,$stop,1000000000"
                $at=$stop
            }
            if($Variant -and $Defect -ceq 'bad_timestamp' -and $ix -eq 8) {
                "NW21_WARM_SAMPLE=tick:$tick index:$ix measured:0"
            } else {
                "NW21_WARM_SAMPLE=tick:$tick index:$ix measured:$([int]($ix -ge 2))"
            }
        }
    }
    foreach($rowCase in @(
        @{name='success';parity=6;timing=4},
        @{name='image_diff';parity=6;timing=0;failure='*full-frame or re-entry parity failed*'},
        @{name='reentry';parity=6;timing=0;failure='*full-frame or re-entry parity failed*'},
        @{name='vacuous';parity=6;timing=0;failure='*parity is vacuous*'},
        @{name='wrong_shader';parity=0;timing=0;failure='*stale or incorrect shader replacement*'},
        @{name='wrong_driver';parity=0;timing=0;failure='*adapter and driver*'},
        @{name='clipped';parity=0;timing=0;failure='*native hardware UHD*'},
        @{name='bad_timestamp';parity=6;timing=2;failure='*incorrect warm sample*'},
        @{name='wrong_digest';parity=0;timing=0;failure='*does not match the build receipt*'},
        @{name='wrong_inventory';parity=0;timing=0;failure='*not bound to the exact native cue*'},
        @{name='bad_software';parity=0;timing=0;failure='*lacks qualified exact nonempty native WARP proof*'}
    )) {
        $defect=$rowCase.name
        $rowDir=Join-Path $temp "post-ab-row-$defect"
        $null=New-Item -ItemType Directory -Path $rowDir
        $rowScript=Join-Path $rowDir 'run-nw21-probes.ps1'
        $rowExe=Join-Path $rowDir 'nw_cube_probe_2160p.exe'
        Copy-Item -LiteralPath $source -Destination $rowScript
        $rowPost=@(
            @{argv='--verify-post-ab-row,post-baseline';rows=@(New-ABRowFixture $false $true $defect)},
            @{argv='--verify-post-ab-row,post-ab-row';rows=@(New-ABRowFixture $true $true $defect)},
            @{argv='--profile-post-ab-row,post-baseline';rows=@(New-ABRowFixture $false $false $defect)},
            @{argv='--profile-post-ab-row,post-ab-row';rows=@(New-ABRowFixture $true $false $defect)}
        )
        $rowSwitch=foreach($item in $rowPost) {
            'case "'+$item.argv+'":'
            $item.rows | ForEach-Object { 'Console.WriteLine(@"'+$_.Replace('"','""')+'");' }
            'return 0;'
        }
        $rowEntry=@"
using System;
public static class PostABRowFixture_${defect} {
    public static int Main(string[] args) {
        switch (String.Join(",", args)) {
        $($rowSwitch -join [Environment]::NewLine)
        default: return 23;
        }
    }
}
"@
        Add-Type -TypeDefinition $rowEntry -OutputAssembly $rowExe -OutputType ConsoleApplication
        $selectedCue=$rowCue | ConvertTo-Json -Depth 12 | ConvertFrom-Json
        if($defect -ceq 'wrong_inventory') { $selectedCue.dispatches[1].shader=999 }
        $digest=if($defect -ceq 'wrong_digest') { '0'*64 } else { Get-NW21Sha256 $rowExe }
        @{schema=1;pr=70;pr_head=('f'*40);scope='post_ab_row';script_sha256=(Get-NW21Sha256 $rowScript);
            profiles=@{'2160p'=@{probe_exe_sha256=$digest;production_nwp_sha256=$sha}};
            post_probe=@{ordinary_package_sha256=$sha;cues=@{'post-ab'=$selectedCue};diagnostic_only=$true;
                additional_dispatches=0;additional_uav_barriers=0;additional_working_buffer_bytes=0;
                warp=@{cue='c_post_ab';tick=7273384;scope='native-WARP-primary';strip=@(3840,128);
                    exact=($defect -cne 'bad_software');ordinary_hits=12;row_hits=12;driver='fixture';
                    image_sha256=('e'*64);normals_sha256=('f'*64)}}} |
            ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $rowDir 'build-receipt.json') -Encoding ASCII
        $out=Join-Path $temp "post-ab-row-$defect.out"
        $err=Join-Path $temp "post-ab-row-$defect.err"
        $collect=Start-NW21ProbeChild $exe @('-NoProfile','-ExecutionPolicy','Bypass','-File','run-nw21-probes.ps1') $rowDir $out $err
        try {
            $code=Complete-NW21ProbeChild $collect 30000 "post AB row $defect owner command"
            if(($code -eq 0) -ne ($defect -ceq 'success')) {
                throw "Unexpected AB row collector status ${code}: $([IO.File]::ReadAllText($err))"
            }
        } finally { Stop-NW21ProbeChild $collect }
        $zips=@(Get-ChildItem -LiteralPath $rowDir -Filter 'nw21-result-*.zip')
        if($zips.Count -ne 1 -or $zips[0].Length -ge 65536) { throw "Expected one compact AB row result archive: $defect" }
        $archive=[IO.Compression.ZipFile]::OpenRead($zips[0].FullName)
        try {
            $entries=@($archive.Entries | ForEach-Object FullName)
            if(@($entries -cmatch '^post-ab-row-[AB][12]\.log$').Count -ne $rowCase.timing -or
               @($entries -cnotmatch '^(build-receipt\.json|summary\.json|post-ab-row-(parity-(ordinary|candidate)|[AB][12])(\.stderr)?\.log)$').Count) {
                throw "Unexpected AB row child, extra phase/scene, or timed parity rejection: $defect"
            }
            $reader=[IO.StreamReader]::new($archive.GetEntry('summary.json').Open())
            try { $received=ConvertFrom-ABRowFixtureReceipt ($reader.ReadToEnd()) } finally { $reader.Dispose() }
            if($received.parity.Count -ne $rowCase.parity) {
                throw "AB row collector lost six exact parity checks: $defect"
            }
            $timings=$received.timings
            $comparisons=$received.comparisons
            $outcome=$received.outcome
            if($defect -ceq 'success') {
                if($outcome.kind -cne 'complete' -or $outcome.scope -cne 'post_ab_row' -or
                   $outcome.success -isnot [bool] -or -not $outcome.success -or
                   (($timings | ForEach-Object case) -join ',') -cne 'post-ab-row-A1,post-ab-row-A1,post-ab-row-B1,post-ab-row-B1,post-ab-row-B2,post-ab-row-B2,post-ab-row-A2,post-ab-row-A2' -or
                   (($timings | ForEach-Object median_ms) -join ',') -cne '64,48,48,36,48,36,64,48' -or
                   @($timings | Where-Object { $_.count -ne 7 }).Count -or
                   $comparisons.Count -ne 2 -or
                   @($comparisons | Where-Object { -not $_.full_display_and_reentry_parity -or $_.paired_ab_percent -ne 25 -or $_.paired_ba_percent -ne 25 }).Count) {
                    throw 'Counterbalanced AB row receipt lost direct timestamps or its exact parity gate'
                }
            } elseif($timings.Count -or $comparisons.Count -or $outcome.kind -cne 'failure' -or
                     $outcome.detail -notlike $rowCase.failure) {
                throw "AB row failure escaped as a performance claim or wrong blocker: $defect"
            }
        } finally { $archive.Dispose() }
    }
    $sixKeys=@('pre-d','pre-e','break','post-aa','post-ab','post-c')
    $sixPackage='cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af'
    $sixCases=[ordered]@{}
    foreach($key in $sixKeys) {
        $spec=@(Get-SixCaseSpec $key)
        $primary=$spec[4];$shader=$spec[5]
        $ops=@(@{instruction=($primary-4);shader=($shader+1);entry='FilmPrepare'},
               @{instruction=($primary-2);shader=($shader+2);entry='FilmRefit'},
               @{instruction=$primary;shader=$shader;entry='CSMain'})
        for($i=3;$i -lt $spec[7];$i++) {
            $ops+=@(@{instruction=($primary+3*($i-2));shader=($shader+$i);entry='FilmCompose'})
        }
        $details=[ordered]@{index=$spec[0];tick=$spec[3];primary=@{instruction=$primary;shader=$shader};
            sequence=@(($spec[1]-1),$spec[1],$spec[3],($spec[2]-1),$spec[2],$spec[3]);
            present=$spec[6];dispatches=$ops;ordinary_sha256=('e'*64)}
        if($key -cin @('pre-d','post-ab')) {
            $details.action='compare';$details.mode="six-$key-stack"
            $details.variant=@{slot=$shader;ordinary=('e'*64);replacement=('f'*64)}
            $details.warp=@{scope='native-WARP-primary';exact=$true;tick=$spec[3];strip=@(3840,128);
                ordinary_hits=100;candidate_hits=100;driver='fixture';image_sha256=('a'*64);normals_sha256=('b'*64)}
        } elseif($key -ceq 'post-aa') {
            $details.action='retained';$details.reason='warp_exit_47'
            $details.attribution=@{tick=$spec[3];source_comment=7396100747;frame_ms=58.7;primary_ms=49.3}
        } else {
            $details.action='profile';$details.reason='missing_stage_attribution_at_this_tick'
            if($key -ceq 'pre-e') { $details.reason='warp_unqualified_receipt' }
        }
        $sixCases[$key]=$details
    }
    function New-SixChildFixture([string]$Key,[string]$Mode,[bool]$Parity,[string]$Defect) {
        $cue=$sixCases[$Key];$tick=$cue.tick
        $candidate=$Mode -cne 'six-cue-baseline'
        "NW21_DIAGNOSTIC_VARIANT=$Mode baseline_package_sha256:$sixPackage modified_shaders:$([int]$candidate)"
        if($candidate) { "NW21_SHADER_DELTA=id:$($cue.variant.slot) from:$($cue.variant.ordinary) to:$($cue.variant.replacement)" }
        $first=if($Parity) { $cue.sequence[0] } else { $tick }
        $native.Replace('tick:0',"tick:$first").Replace("package_sha256:$sha","package_sha256:$sixPackage")
        'NW21_ADAPTER=vendor:10DE device:2C05 name:"NVIDIA GeForce RTX 5070 Ti" driver:32.0.16.1088 software:0 fixture:1'
        if($Parity) {
            foreach($i in 0..5) {
                $word=if($i -eq 5) { '2' } else { ('01234'[$i]).ToString() }
                if($Key -ceq 'pre-d' -and $candidate -and $Defect -ceq 'parity' -and $i -in @(2,5)) { $word='f' }
                "NW21_SIX_CUE_HASH=index:$i tick:$($cue.sequence[$i]) rgba8_sha256:$($word*64)"
            }
            return
        }
        foreach($i in 0..8) {
            $start=1700000000000000000L+$i*100000000L
            $span=if($candidate) { 48000000L } else { 64000000L }
            "NW_GPU_STAGE_V1=$i,$tick,frame,4294967295,0,$tick,$start,$($start+$span),1000000000"
            $at=$start
            foreach($op in $cue.dispatches) {
                $ms=if($op.shader -ne $cue.primary.shader) { 100000L } elseif($i -lt 2) { 30000000L } elseif($candidate) { 36000000L } else { 48000000L }
                "NW_GPU_STAGE_V1=$i,$tick,dispatch,$($op.instruction),$($op.shader),$tick,$at,$($at+$ms),1000000000"
                $at+=$ms
            }
            foreach($stage in @('display_dispatch','display_copy')) {
                "NW_GPU_STAGE_V1=$i,$tick,$stage,$($cue.present),0,$tick,$at,$($at+10000L),1000000000"
                $at+=10000L
            }
            $keep=[int]($i -ge 2)
            if($Key -ceq 'pre-d' -and $candidate -and $Defect -ceq 'timestamp' -and $i -eq 8) { $keep=0 }
            "NW21_WARM_SAMPLE=tick:$tick index:$i measured:$keep"
        }
    }
    foreach($defect in @('success','parity','timestamp')) {
        $sixDir=Join-Path $temp "six-uhd-$defect"
        $null=New-Item -ItemType Directory -Path $sixDir
        $sixScript=Join-Path $sixDir 'run-nw21-probes.ps1'
        $sixExe=Join-Path $sixDir 'nw_cube_probe_2160p.exe'
        Copy-Item -LiteralPath $source -Destination $sixScript
        $sixPost=@(foreach($key in $sixKeys) {
            if($sixCases[$key].action -ceq 'retained') { continue }
            $baseMode='six-cue-baseline'
            @{argv="--profile-six-cue,$key,$baseMode";rows=@(New-SixChildFixture $key $baseMode $false $defect)}
            if($sixCases[$key].action -ceq 'compare') {
                $mode=$sixCases[$key].mode
                @{argv="--verify-six-cue,$key,$baseMode";rows=@(New-SixChildFixture $key $baseMode $true $defect)}
                @{argv="--verify-six-cue,$key,$mode";rows=@(New-SixChildFixture $key $mode $true $defect)}
                @{argv="--profile-six-cue,$key,$mode";rows=@(New-SixChildFixture $key $mode $false $defect)}
            }
        })
        $sixSwitch=foreach($item in $sixPost) {
            'case "'+$item.argv+'":'
            $item.rows | ForEach-Object { 'Console.WriteLine(@"'+$_.Replace('"','""')+'");' }
            'return 0;'
        }
        $sixEntry=@"
using System;
public static class SixCueFixture_$($defect) {
    public static int Main(string[] args) {
        switch (String.Join(",", args)) {
        $($sixSwitch -join [Environment]::NewLine)
        default: return 23;
        }
    }
}
"@
        Add-Type -TypeDefinition $sixEntry -OutputAssembly $sixExe -OutputType ConsoleApplication
        @{schema=1;pr=70;pr_head=('f'*40);scope='six_cue_uhd';script_sha256=(Get-NW21Sha256 $sixScript);
            profiles=@{'2160p'=@{probe_exe_sha256=(Get-NW21Sha256 $sixExe);production_nwp_sha256=$sixPackage}};
            six_cue_probe=@{ordinary_head='f3460653852e5fad7210c51aca106b279f3c3a84';ordinary_package_sha256=$sixPackage;
                diagnostic_only=$true;additional_dispatches=0;additional_uav_barriers=0;additional_working_buffer_bytes=0;cases=$sixCases}} |
            ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $sixDir 'build-receipt.json') -Encoding ASCII
        $out=Join-Path $temp "six-uhd-$defect.out"
        $err=Join-Path $temp "six-uhd-$defect.err"
        $collect=Start-NW21ProbeChild $exe @('-NoProfile','-ExecutionPolicy','Bypass','-File','run-nw21-probes.ps1') $sixDir $out $err
        try {
            $code=Complete-NW21ProbeChild $collect 45000 "six-cue $defect owner command"
            if(($code -eq 0) -ne ($defect -ceq 'success')) {
                throw "Unexpected six-cue collector status $($code): $([IO.File]::ReadAllText($err))"
            }
        } finally { Stop-NW21ProbeChild $collect }
        $zips=@(Get-ChildItem -LiteralPath $sixDir -Filter 'nw21-result-*.zip')
        if($zips.Count -ne 1 -or $zips[0].Length -ge 131072) { throw "Expected compact six-cue result ZIP: $defect" }
        $archive=[IO.Compression.ZipFile]::OpenRead($zips[0].FullName)
        try {
            $reader=[IO.StreamReader]::new($archive.GetEntry('summary.json').Open())
            try { $decoded=ConvertFrom-Json -InputObject ($reader.ReadToEnd()) }
            finally { $reader.Dispose() }
            $received=@(foreach($item in $decoded) { $item })
            $cmp=@($received | Where-Object { $_.kind -ceq 'six_cue_comparison' })
            $bad=@($received | Where-Object { $_.kind -ceq 'six_cue_failed' })
            $ab=@($cmp | Where-Object { $_.cue -ceq 'post-ab' })
            $profiles=@($received | Where-Object { $_.kind -ceq 'six_cue_attribution_only' })
            $historical=@($received | Where-Object { $_.kind -ceq 'six_cue_retained' })
            if($ab.Count -ne 2 -or @($ab | Where-Object { $_.paired_ab_percent -ne 25 -or $_.paired_ba_percent -ne 25 }).Count -or
               ($profiles.cue -join ',') -cne 'pre-e,break,post-c' -or $historical.Count -ne 1 -or $historical[0].cue -cne 'post-aa') {
                throw "Six-cue run did not preserve all independent outcomes: $defect"
            }
            if($defect -ceq 'success') {
                if($cmp.Count -ne 4 -or $bad.Count -or $received[-1].kind -cne 'complete') { throw 'Valid batch should accept both comparisons' }
            } else {
                $stageFiles=@($archive.Entries | ForEach-Object { $_.FullName } | Where-Object { $_ -cmatch '^six-pre-d-[AB][12]\.log$' })
                if($cmp.Count -ne 2 -or $bad.Count -ne 1 -or $bad[0].cue -cne 'pre-d' -or
                   $received[-1].kind -cne 'failure' -or ($defect -ceq 'parity' -and $stageFiles.Count -ne 0) -or
                   ($defect -ceq 'timestamp' -and ($stageFiles.Count -ne 2 -or $bad[0].detail -notlike '*incorrect warm sample*'))) {
                    throw "Invalid batch comparison escaped its own gate: $defect"
                }
            }
        } finally { $archive.Dispose() }
    }
    Write-Output 'NW21_WINPS51_SIX_CUE=all_cues,per_case_parity,isolated_failures,matched_timing,one_zip'
    Write-Output 'NW21_WINPS51_POST_AB_ROW=shader169_only,native_adapter,nonvacuous_cuts_and_reentry,ABBA_two_plus_seven,fail_closed_one_zip'
    Write-Output 'NW21_WINPS51_POST_AB_PACKET=exact_split_replays,pinned_boundary_only,refusal_no_packet,ab_parity_no_timing,one_command_zip'
    Write-Output 'NW21_WINPS51_POST_PRIMARY_TAPS=pinned_original_and_replay,observer_effect_refused,authenticated_packets,parity_gated_phases,one_command_zip'
    Write-Output 'NW21_WINPS51_POST_STAGE=retained_ordinary,parity_gated_phases,first_unequal_bank_channel,bounded_display_fallback,one_command_zip'
    Write-Output 'NW21_WINPS51_POST_SPLIT=ordinary_first,exact_stage_order,full_frame_reentry,three_direct_spans,one_command_zip'
    Write-Output 'NW21_WINPS51_PRE_HEIGHT=warm_exclusions,exact_timestamp_math,two_ticks,full_frame_reentry_gate'
    Write-Output 'NW21_WINPS51_SHIPPING_CADENCE=native_4096_desktop,integer_qpc,same_cue_and_windows,p50_p95,fail_closed,one_command_zip'
    Write-Output 'NW21_WINPS51_C_BREAK_AGGREGATION=two_ticks,seven_samples,prepare_primary,transition_parity'
    Write-Output 'NW21_WINPS51_CHILD_REGRESSION=fast_zero,fast_nonzero,dual_large_streams,overlap,bounded_timeout'
} finally {
    # Never re-use the fixture directory or any user file.
    Remove-Item -LiteralPath $temp -Recurse -Force
}
