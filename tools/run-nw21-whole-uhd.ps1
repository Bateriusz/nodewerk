[CmdletBinding()]
param([switch]$VerifyBundle,[switch]$SelfTest)
$ErrorActionPreference='Stop'
$AllCues=32767
$ExpectedPackage='788da6324579b1a2b2302035d207c83425f4bb6e06fa99bab7d0352464d15417'
$ExpectedScore='edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d'
function Check($condition,[string]$why) { if(-not $condition){ throw $why } }
function Take-One([string[]]$lines,[string]$pattern,[string]$why) {
    $hits=@($lines | Where-Object { $_ -cmatch $pattern })
    Check ($hits.Count -eq 1) $why
    return [regex]::Match($hits[0],$pattern)
}
function Approx([double[]]$values,[double]$rank) {
    Check ($values.Count -gt 0) 'No samples for percentile'
    $ordered=@($values | Sort-Object)
    return $ordered[[int][Math]::Ceiling($rank*$ordered.Count)-1]
}
function Flags([int]$mask,[int]$i) { return (($mask -band (1 -shl $i)) -ne 0) }
function File-Sha([string]$file) { return (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() }

function Compare-Case($case,$baseline,$candidate) {
    $c=[int]$case.index
    $n=0
    for($i=0;$i -lt $case.parity.Count;$i++){
        $key="$c/${i}"
        Check ($baseline.ContainsKey($key) -and $candidate.ContainsKey($key)) 'Missing full-frame hash'
        if($baseline[$key] -cne $candidate[$key]){ $n++ }
    }
    return $n
}
function Read-Hashes([string[]]$lines,$cases,[int]$mask,[bool]$ordinary=$false) {
    $rows=@{}
    foreach($line in $lines){
        if(-not $line.StartsWith('NW21_WHOLE_HASH=')){ continue }
        Check ($line -cmatch '^NW21_WHOLE_HASH=cue:(\d+) index:(\d+) tick:(\d+) rgba8:([0-9a-f]{64})$') 'Invalid full-frame hash'
        $i,$j,$t,$h=[int]$Matches[1],[int]$Matches[2],[int]$Matches[3],$Matches[4]
        Check ($i -lt $cases.Count -and (Flags $mask $i)) 'Unrequested hash cue'
        $c=$cases[$i]; $key="$i/$j"
        Check ($j -lt $c.parity.Count -and $t -eq [int]$c.parity[$j] -and -not $rows.ContainsKey($key)) 'Hash order/tick mismatch'
        $rows[$key]=$h
    }
    $expected=0
    foreach($c in $cases){
        $i=[int]$c.index
        if(-not (Flags $mask $i)){ continue }
        $expected+=$c.parity.Count
        $reentry=$c.parity.Count-1
        $first=[Array]::IndexOf([int[]]$c.parity,[int]$c.points[0].tick)
        Check ($first -ge 0 -and $first -lt $reentry -and $rows.ContainsKey("$i/$first") -and
               $rows.ContainsKey("$i/$reentry")) 'Incomplete re-entry hashes'
        if($ordinary){ Check ($rows["$i/$first"] -ceq $rows["$i/$reentry"]) 'Ordinary re-entry is not repeatable' }
    }
    Check ($rows.Count -eq $expected) 'Incomplete frame/cut hash inventory'
    return $rows
}
function Get-Points($cases,[int]$mask) {
    $points=[ordered]@{}
    foreach($c in $cases){
        if(-not (Flags $mask ([int]$c.index))){ continue }
        foreach($p in $c.points){
            $k=[string]$p.tick
            Check (-not $points.Contains($k) -and [int]$p.repeats -in (5,9)) 'Invalid sample schema'
            $points[$k]=[pscustomobject]@{case=$c;point=$p}
        }
    }
    return $points
}
function Add-Stage-Timings([string[]]$lines,$cases,[int]$mask,[string]$arm,[string]$mode,$summary) {
    $conditions=Get-Points $cases $mask
    $ticks=@{}
    $markers=@{}
    foreach($line in $lines){
        if($line.StartsWith('NW21_WHOLE_WARM=')){
            Check ($line -cmatch '^NW21_WHOLE_WARM=cue:(\d+) tick:(\d+) index:(\d+) measured:([01])$') 'Malformed warm marker'
            $i,$t,$j,$measured=[int]$Matches[1],$Matches[2],[int]$Matches[3],[int]$Matches[4]
            Check ($conditions.Contains($t) -and $i -eq [int]$conditions[$t].case.index -and
                   $j -lt [int]$conditions[$t].point.repeats -and [bool]$measured -eq ($j -ge 2) -and
                   -not $markers.ContainsKey("$t/$j")) 'Unexpected warm disposition'
            $markers["$t/$j"]=1
        }
        if(-not $line.StartsWith('NW_GPU_STAGE_V1=')){ continue }
        Check ($line -cmatch '^NW_GPU_STAGE_V1=(\d+),(\d+),([a-z_]+),(\d+),(\d+),(\d+),(\d+),(\d+),(\d+)$') 'Malformed GPU timestamp'
        $frame,$tick,$kind,$instruction,$shader,$action,$a,$b,$freq=[long]$Matches[1],$Matches[2],$Matches[3],
            $Matches[4],$Matches[5],$Matches[6],[long]$Matches[7],[long]$Matches[8],[long]$Matches[9]
        Check ($conditions.Contains($tick) -and $freq -gt 0 -and $b -gt $a -and $tick -ceq $action) 'Unexpected GPU timestamp or action tick'
        if(-not $ticks.ContainsKey($tick)){ $ticks[$tick]=@{} }
        if(-not $ticks[$tick].ContainsKey($frame)){ $ticks[$tick][$frame]=@{} }
        $key="$kind/$instruction/$shader"
        Check (-not $ticks[$tick][$frame].ContainsKey($key)) 'Repeated GPU stage'
        $ticks[$tick][$frame][$key]=1000.0*($b-$a)/$freq
    }
    $expectedMarkers=0
    $result=[System.Collections.Generic.List[object]]::new()
    foreach($tick in $conditions.Keys){
        $c=$conditions[$tick].case; $p=$conditions[$tick].point
        $expectedMarkers+=[int]$p.repeats
        Check ($ticks.ContainsKey($tick)) 'Missing GPU tick'
        $frames=@($ticks[$tick].Keys | Sort-Object)
        Check ($frames.Count -eq [int]$p.repeats) 'Wrong GPU frame count'
        $want=[ordered]@{'frame/4294967295/0'='frame'}
        foreach($i in $c.schedule){ $want["dispatch/$($i.instruction)/$($i.shader)"]=[string]$i.entry }
        $want["display_dispatch/$($c.present)/0"]='display_dispatch'
        $want["display_copy/$($c.present)/0"]='display_copy'
        foreach($f in $frames){ Check ($ticks[$tick][$f].Count -eq $want.Count) 'Wrong GPU stage count' }
        foreach($stage in $want.Keys){
            foreach($f in $frames){ Check ($ticks[$tick][$f].ContainsKey($stage)) 'GPU stage not bound to authored schedule' }
            $v=@($frames | Select-Object -Skip 2 | ForEach-Object { $ticks[$tick][$_][$stage] })
            $result.Add([ordered]@{kind='gpu_ms';arm=$arm;mode=$mode;cue=[int]$c.index;tick=[int]$tick;
                stage=$stage;entry=$want[$stage];samples=$v.Count;p50=Approx $v .5;p95=Approx $v .95})
        }
    }
    Check ($markers.Count -eq $expectedMarkers) 'Incomplete warm-up markers'
    foreach($row in $result){ $summary.Add($row) }
}
function Add-Paired-Gpu($summary) {
    $byKey=@{}; $candidates=[System.Collections.Generic.List[object]]::new()
    foreach($r in $summary.ToArray()){
        if($r.kind -cne 'gpu_ms'){continue}
        $key="$($r.cue)/$($r.tick)/$($r.stage)/$($r.mode)/$($r.arm)"
        Check (-not $byKey.ContainsKey($key)) 'Repeated paired GPU receipt'
        $byKey[$key]=$r
        if($r.arm -in @('B1','combined-B1')){ $candidates.Add($r) }
    }
    foreach($r in $candidates){
        $prefix="$($r.cue)/$($r.tick)/$($r.stage)"
        $second=if($r.arm -ceq 'B1'){'B2'}else{'combined-B2'}
        $a="$prefix/whole-0/A1"; $b="$prefix/whole-0/A2"; $c="$prefix/$($r.mode)/$second"
        if(-not ($byKey.ContainsKey($a) -and $byKey.ContainsKey($b) -and $byKey.ContainsKey($c))){continue}
        $a1=$byKey[$a].p50; $a2=$byKey[$b].p50; $b1=$r.p50; $b2=$byKey[$c].p50
        $summary.Add([ordered]@{kind='paired_gpu_ms';scope=$r.arm;mode=$r.mode;cue=$r.cue;tick=$r.tick;
            stage=$r.stage;entry=$r.entry;a1=$a1;b1=$b1;b2=$b2;a2=$a2;
            paired_ab_percent=100.0*($a1-$b1)/$a1;paired_ba_percent=100.0*($a2-$b2)/$a2})
    }
}
function Add-Cadence([string[]]$lines,$manifest,[string]$mode,$summary) {
    $null=Take-One $lines ('^NW20_AUDIO_FORMAT=NWAS4 NW20_SCORE_SHA256='+$manifest.score+'$') 'Wrong soundtrack'
    $null=Take-One $lines '^NW20_PLAYBACK=natural tick:\d+ visible_cues:15 coda:0 presentation_end_tick:10368023 closing_caption_presented:1$' 'Playback did not complete naturally'
    $null=Take-One $lines '^NW20_LAST_CUE=14 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0$' 'Audio continuity failure'
    $h=Take-One $lines '^NW21_CADENCE=app_present_return qpc_frequency:(\d+) count:(\d+)$' 'No app timestamp stream'
    $freq=[long]$h.Groups[1].Value; $expected=[int]$h.Groups[2].Value
    Check ($freq -gt 0 -and $expected -gt 15) 'Invalid QPC header'
    $cells=@{}; $count=0; $oldTick=-1L; $oldQpc=0L; $oldCue=-1
    foreach($line in $lines){
        if(-not $line.StartsWith('NW21_APP_PRESENT=')){ continue }
        Check ($line -cmatch '^NW21_APP_PRESENT=(\d+),(\d+),(\d+)$') 'Malformed playback row'
        $t,$cue,$q=[long]$Matches[1],[int]$Matches[2],[long]$Matches[3]
        Check ($t -gt $oldTick -and $q -gt $oldQpc -and $cue -ge $oldCue -and $cue -lt 15 -and
               $t -ge [int]$manifest.cases[$cue].begin -and $t -lt [int]$manifest.cases[$cue].end) 'Invalid playback order'
        if($cue -eq $oldCue){
            if(-not $cells.ContainsKey($cue)){ $cells[$cue]=[System.Collections.Generic.List[double]]::new() }
            $cells[$cue].Add(1000.0*($q-$oldQpc)/$freq)
        }
        $oldTick=$t; $oldCue=$cue; $oldQpc=$q; $count++
    }
    Check ($count -eq $expected -and $cells.Count -eq 15) 'Incomplete ordinary playback data'
    foreach($i in 0..14){
        $v=@($cells[$i].ToArray())
        $summary.Add([ordered]@{kind='app_present_return_ms';mode=$mode;cue=$i;name=$manifest.cases[$i].name;
            samples=$v.Count;p50=Approx $v .5;p95=Approx $v .95;at_least_45ms=@($v | Where-Object {$_ -ge 45}).Count})
    }
}

if($SelfTest){
    Check ((Approx @(50,33,16) .5) -eq 33) 'Wrong median'
    $row=[pscustomobject]@{index=0;parity=@(0,2,3,2);points=@([pscustomobject]@{tick=2;repeats=5})}
    $text=@(); $h='a'*64
    foreach($i in 0..3){ $text+="NW21_WHOLE_HASH=cue:0 index:$i tick:$($row.parity[$i]) rgba8:$h" }
    $left=Read-Hashes $text @($row) 1
    $right=Read-Hashes $text @($row) 1
    Check ((Compare-Case $row $left $right) -eq 0) 'Rejected matched frame hashes'
    $right['0/2']='b'*64
    Check ((Compare-Case $row $left $right) -eq 1) 'Accepted changed frame'
    $rejected=$false
    try { $null=Read-Hashes $text[0..2] @($row) 1 } catch { $rejected=$true }
    Check $rejected 'Accepted missing re-entry'
    $profileCase=[pscustomobject]@{index=0;points=@([pscustomobject]@{tick=2;repeats=5});
        schedule=@([pscustomobject]@{instruction=3;shader=4;entry='CSMain'});present=5}
    $gpu=@()
    foreach($i in 0..4){
        $start=100000+100*$i; $stop=$start+20
        $gpu+="NW_GPU_STAGE_V1=$i,2,frame,4294967295,0,2,$start,$stop,1000"
        $gpu+="NW_GPU_STAGE_V1=$i,2,dispatch,3,4,2,$start,$stop,1000"
        $gpu+="NW_GPU_STAGE_V1=$i,2,display_dispatch,5,0,2,$start,$stop,1000"
        $gpu+="NW_GPU_STAGE_V1=$i,2,display_copy,5,0,2,$start,$stop,1000"
        $gpu+="NW21_WHOLE_WARM=cue:0 tick:2 index:$i measured:$([int]($i -ge 2))"
    }
    $collected=[System.Collections.Generic.List[object]]::new()
    foreach($ab in @('A1','A2','B1','B2')){
        $mode=if($ab[0] -ceq 'A'){'whole-0'}else{'whole-1'}
        Add-Stage-Timings $gpu @($profileCase) 1 $ab $mode $collected
    }
    Check ($collected.Count -eq 16 -and $collected[0].samples -eq 3 -and $collected[0].p50 -eq 20) 'Wrong stage/round calculation'
    Add-Paired-Gpu $collected
    Check ($collected.Count -eq 20 -and $collected[19].paired_ab_percent -eq 0) 'Wrong paired frame timing'
    $rejected=$false
    try { Add-Stage-Timings $gpu[1..24] @($profileCase) 1 'B2' 'whole-1' $collected } catch { $rejected=$true }
    Check ($rejected -and $collected.Count -eq 20) 'Accepted truncated timestamp stream'
    $cc=@();$lines=@("NW20_AUDIO_FORMAT=NWAS4 NW20_SCORE_SHA256=$ExpectedScore",
       'NW20_PLAYBACK=natural tick:10368040 visible_cues:15 coda:0 presentation_end_tick:10368023 closing_caption_presented:1',
       'NW20_LAST_CUE=14 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0',
       'NW21_CADENCE=app_present_return qpc_frequency:1000 count:30')
    foreach($i in 0..14){
        $t=100*$i; $end=$t+100
        $cc+=[pscustomobject]@{name="cue-$i";begin=$t;end=$end}
        $lines+="NW21_APP_PRESENT=$t,$i,$(1000+$t)"
        $lines+="NW21_APP_PRESENT=$($t+33),$i,$(1033+$t)"
    }
    Add-Cadence $lines ([pscustomobject]@{score=$ExpectedScore;cases=$cc}) 'whole-0' $collected
    Check ($collected.Count -eq 35 -and $collected[34].p50 -eq 33) 'Wrong independent cadence calculation'
    Write-Output 'NW21_WHOLE_POWERSHELL_SELFTEST=pass'
    return
}

$manifestPath=Join-Path $PSScriptRoot 'whole-uhd-manifest.json'
$exe=Join-Path $PSScriptRoot 'the-cube-whole-uhd.exe'
$m=Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
Check ($m.schema -ceq 'nw21.uhd.batch.v1' -and $m.release -eq $true -and $m.total_cues -eq 15 -and
       $m.cases.Count -eq 15 -and $m.modes.Count -eq 8 -and $m.package -ceq $ExpectedPackage -and
       $m.score -ceq $ExpectedScore -and ($m.extent -join 'x') -ceq '3840x2160' -and
       $m.revision -cmatch '^[a-f0-9]{40}$' -and $m.exe_sha256 -cmatch '^[a-f0-9]{64}$' -and
       $m.collector_sha256 -cmatch '^[a-f0-9]{64}$') 'Unexpected sealed bundle manifest'
Check ((File-Sha $exe) -ceq $m.exe_sha256 -and (File-Sha $PSCommandPath) -ceq $m.collector_sha256) 'EXE or collector hash changed'
for($i=0;$i -lt 8;$i++){
    Check ($m.modes[$i].mode -ceq "whole-$i" -and $m.modes[$i].mask -eq $i -and
           $m.modes[$i].cues -ge 0 -and $m.modes[$i].cues -le $AllCues) 'Wrong mode table'
}
if($VerifyBundle){ Write-Output 'NW21_WHOLE_BUNDLE=verified hardware:not_run'; return }

$summary=[System.Collections.Generic.List[object]]::new()
$uid=[Guid]::NewGuid().ToString('N').Substring(0,12)
$out=Join-Path $PSScriptRoot "whole-uhd-result-$uid"
$zip="$out.zip"
$null=New-Item -Path $out -ItemType Directory
Copy-Item -LiteralPath $manifestPath -Destination $out
$script:device=$null
function Run-Case([string]$kind,[int]$mode,[int]$mask,[string]$key){
    Write-Host "Running $key"
    $opt=@("--whole-uhd-$kind","whole-$mode")
    if($kind -ne 'cadence'){ $opt+=("$mask") }
    $stdout=Join-Path $out "$key.log"; $stderr=Join-Path $out "$key.stderr.log"
    $p=Start-Process -FilePath $exe -ArgumentList $opt -WorkingDirectory $PSScriptRoot -Wait -PassThru `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    $summary.Add([ordered]@{kind='process';key=$key;mode=$mode;mask=$mask;exit_code=$p.ExitCode})
    Check ($p.ExitCode -eq 0) "$key execution failed ($($p.ExitCode))"
    $lines=@(Get-Content -LiteralPath $stdout)
    $native=Take-One $lines ('^NW21_NATIVE=tick:\d+ render:3840x2160 output_rgba32f_bytes:132710400 display:3840x2160 backbuffer:3840x2160 buffer_count:\d+ dxgi_source:3840x2160 client:3840x2160 per_monitor_dpi:\d+ monitor:(-?\d+),(-?\d+),(-?\d+),(-?\d+) monitor_contains_client:1 native_extent:1 presented:1 package_sha256:'+$m.package+'$') "$key lacks exact native render/source/backbuffer/client"
    Check (([int]$native.Groups[3].Value-[int]$native.Groups[1].Value -eq 3840) -and
           ([int]$native.Groups[4].Value-[int]$native.Groups[2].Value -eq 2160)) "$key requires 3840x2160 desktop for all arms"
    $adapter=Take-One $lines '^NW21_ADAPTER=vendor:10DE device:([0-9A-Fa-f]+) name:"[^"]+" driver:([^ ]+) software:0 ' "$key did not measure an NVIDIA hardware adapter"
    $monitor=Take-One $lines '^NW21_MONITOR=device:(.+) primary:[01] bounds:(-?\d+,-?\d+,-?\d+,-?\d+)$' "$key missing monitor identity"
    $id=$adapter.Groups[1].Value+'/'+$adapter.Groups[2].Value+'/'+$monitor.Groups[1].Value+'/'+$monitor.Groups[2].Value
    if($null -eq $script:device){ $script:device=$id }
    Check ($script:device -ceq $id) "$key changed adapter/driver/display"
    $changes=@($m.modes[$mode].slots)
    $null=Take-One $lines ('^NW21_DIAGNOSTIC_VARIANT=whole-'+$mode+' baseline_package_sha256:'+$m.package+
                           ' modified_shaders:'+$changes.Count+'$') "$key missing exact mode declaration"
    $rows=@($lines | Where-Object { $_.StartsWith('NW21_SHADER_DELTA=') })
    Check ($changes.Count -eq $rows.Count) "$key unexpected shader count"
    for($i=0;$i -lt $rows.Count;$i++){
        $slot=$changes[$i]
        Check ($rows[$i] -ceq "NW21_SHADER_DELTA=id:$($slot.id) from:$($slot.original) to:$($slot.replacement)") "$key wrong shader digest"
    }
    return $lines
}
$compared=@{}
$combined=0
$complete=$false
try {
    $base=Read-Hashes (Run-Case 'hash' 0 $AllCues 'parity-ordinary') $m.cases $AllCues $true
    foreach($mode in @(1,2,4)){
        $mask=[int]$m.modes[$mode].cues
        try {
            $other=Read-Hashes (Run-Case 'hash' $mode $mask "parity-$mode") $m.cases $mask
            $good=0
            foreach($c in $m.cases){
                $i=[int]$c.index
                if(-not (Flags $mask $i)){continue}
                $bad=Compare-Case $c $base $other
                if($bad -eq 0){$good=$good -bor (1 -shl $i)}
                $summary.Add([ordered]@{kind='rgba8_parity';mode=$mode;cue=$i;
                    frames=$c.parity.Count;differences=$bad;exact=($bad -eq 0)})
            }
            if($good -gt 0){$compared[$mode]=$good}
            if($good -eq $mask){$combined=$combined -bor $mode}
        } catch { $summary.Add([ordered]@{kind='failed_case';stage='parity';mode=$mode;why=$_.Exception.Message}) }
    }
    if($combined -gt 0){
        try {
            $all=Read-Hashes (Run-Case 'hash' $combined $AllCues "parity-combined-$combined") $m.cases $AllCues
            $good=$true
            foreach($c in $m.cases){
                $bad=Compare-Case $c $base $all
                if($bad -ne 0){$good=$false}
                $summary.Add([ordered]@{kind='combined_rgba8_parity';mode=$combined;cue=$c.index;
                    frames=$c.parity.Count;differences=$bad;exact=($bad -eq 0)})
            }
            if(-not $good){$combined=0}
        } catch { $summary.Add([ordered]@{kind='failed_case';stage='combined_parity';mode=$combined;why=$_.Exception.Message});$combined=0 }
    }
    Add-Stage-Timings (Run-Case 'profile' 0 $AllCues 'profile-A1') $m.cases $AllCues 'A1' 'whole-0' $summary
    foreach($mode in @(1,2,4)){
        if(-not $compared.ContainsKey($mode)){continue}
        foreach($visit in @('B1','B2')){
            try {
                $mask=$compared[$mode]
                Add-Stage-Timings (Run-Case 'profile' $mode $mask "profile-$mode-$visit") $m.cases $mask $visit "whole-$mode" $summary
            } catch { $summary.Add([ordered]@{kind='failed_case';stage='profile';mode=$mode;arm=$visit;why=$_.Exception.Message}) }
        }
    }
    if($combined -gt 0){
        foreach($visit in @('B1','B2')){
            try {
                Add-Stage-Timings (Run-Case 'profile' $combined $AllCues "profile-combined-$visit") $m.cases $AllCues "combined-$visit" "whole-$combined" $summary
            } catch { $summary.Add([ordered]@{kind='failed_case';stage='combined_profile';mode=$combined;arm=$visit;why=$_.Exception.Message}) }
        }
    }
    Add-Stage-Timings (Run-Case 'profile' 0 $AllCues 'profile-A2') $m.cases $AllCues 'A2' 'whole-0' $summary
    Add-Paired-Gpu $summary
    if($combined -gt 0){
        Add-Cadence (Run-Case 'cadence' 0 $AllCues 'play-ordinary') $m 'whole-0' $summary
        Add-Cadence (Run-Case 'cadence' $combined $AllCues "play-combined-$combined") $m "whole-$combined" $summary
    }
    $complete=$true
} finally {
    $summary.Add([ordered]@{kind='complete';collected=$complete;combined_visual_mode=$combined;
        full_display_parity_required=$true;metric='GPU timestamp and app Present returns are separate; no scanout claim'})
    ConvertTo-Json -InputObject ($summary.ToArray()) -Depth 12 | Set-Content -LiteralPath (Join-Path $out 'summary.json') -Encoding UTF8
    Compress-Archive -LiteralPath @((Get-ChildItem -LiteralPath $out -File | Select-Object -ExpandProperty FullName)) -DestinationPath $zip
    Write-Host "Return only: $zip"
}
