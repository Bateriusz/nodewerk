# Windows PowerShell 5.1. Collect only readback digests, structured timings and receipts.
[CmdletBinding()]
param([switch]$VerifyBundle,[switch]$SelfTest)
$ErrorActionPreference='Stop'
Set-StrictMode -Version 2.0
$CommonSha='1e1fdbe0009598ae8341bd7f0331f505a56578ca3eb4b5a78db186965f55ec46'
$ScoreSha='edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d'
$EndTick=10368023
function Check($condition,[string]$message){ if(-not $condition){ throw "NW23: $message" } }
function Sha([string]$path){
    $alg=[Security.Cryptography.SHA256]::Create()
    try{$f=[IO.File]::OpenRead($path);try{return [BitConverter]::ToString($alg.ComputeHash($f)).Replace('-','').ToLowerInvariant()}finally{$f.Dispose()}}finally{$alg.Dispose()}
}
function One([string[]]$lines,[string]$pattern,[string]$why){
    $hits=@($lines -cmatch $pattern)
    Check ($hits.Count -eq 1) $why
    return [regex]::Match($hits[0],$pattern)
}
function Pct([double[]]$sorted,[double]$q){ return $sorted[[int][Math]::Ceiling($q*$sorted.Length)-1] }
function Stats([double[]]$values){
    Check ($values.Length -gt 0) 'No timing samples'
    $sorted=[double[]]$values.Clone(); [array]::Sort($sorted)
    return [ordered]@{samples=$sorted.Length;p50_ms=(Pct $sorted .5);p95_ms=(Pct $sorted .95);
        at_least_25ms=@($values -ge 25).Count;max_ms=$sorted[-1]}
}
function Select-Cue($m,[int]$tick){
    for($i=0;$i -lt $m.cases.Count;$i++){
        if($m.cases[$i].begin -le $tick -and $tick -lt $m.cases[$i].end){return $i}
    }
    throw 'NW23: Tick outside the film'
}
function Validate-Manifest($m){
    Check ($m.schema -ceq 'nw23.dxr.comparison.v1' -and ($m.release -is [bool]) -and $m.release -and
        $m.package -ceq $CommonSha -and $m.score -ceq $ScoreSha -and ($m.extent -join ',') -ceq '3840,2160' -and
        $m.cases.Count -eq 15) 'Wrong film, profile or release manifest'
    foreach($key in @('head','revision','tree')){Check ($m.$key -cmatch '^[0-9a-f]{40}$') 'Missing Git binding'}
    foreach($key in @('exe_sha256','sidecar_sha256','collector_sha256')){Check ($m.$key -cmatch '^[0-9a-f]{64}$') 'Missing bundle hash'}
    $end=0; $known=@{}; $allPoints=@{}
    for($i=0;$i -lt 15;$i++){
        $c=$m.cases[$i]
        Check ([int]$c.index -eq $i -and [int]$c.begin -eq $end -and [int]$c.end -gt $end -and
            [int]$c.end -le $EndTick -and ([string]$c.name).Length -in (1..80) -and @($c.points).Count -in (1..8) -and
            @($c.schedule).Count -in (1..256) -and [int]$c.present -gt 0) 'Invalid cue schedule'
        $end=[int]$c.end; $wanted=[Collections.Generic.List[int]]::new()
        if([int]$c.begin -gt 0){$wanted.Add([int]$c.begin-1)}
        $wanted.Add([int]$c.begin)
        foreach($p in $c.points){
            $t=[int]$p.tick
            Check ($t -ge [int]$c.begin -and $t -lt $end -and -not $allPoints.ContainsKey($t) -and
                [int]$p.repeats -eq 9) 'Invalid fixed sample or warm count'
            $allPoints[$t]=1; $wanted.Add($t)
        }
        $wanted.Add($end-1); if($end -lt $EndTick){$wanted.Add($end)}; $wanted.Add([int]$c.points[0].tick)
        Check (($wanted.ToArray() -join ',') -ceq ($c.parity -join ',')) 'Missing exact boundaries or re-entry'
        $local=@{}; $instr=-1
        Check ($c.ray_route -cin @('world','partition-fine','partition-broad') -and
            (($c.ray_route -ceq 'partition-fine') -eq ([int]$c.as_partition_cut_bounds -gt 0))) 'Unqualified DXR route or bounds'
        foreach($s in $c.schedule){
            $slot=[int]$s.shader; $pc=[int]$s.instruction
            Check ($slot -gt 0 -and $pc -gt $instr -and $pc -lt [int]$c.present -and
                $s.entry -cmatch '^[A-Za-z][A-Za-z0-9_]{0,80}$') 'Invalid or unordered GPU stage'
            $local[$slot]=1;$instr=$pc
        }
        foreach($slot in $c.ray_slots){
            $k=[int]$slot
            Check ($local.ContainsKey($k) -and -not $known.ContainsKey($k)) 'DXR slot does not uniquely bind to cue'
            $known[$k]=$i
        }
    }
    Check ($end -eq $EndTick -and $known.Count -eq 19 -and @($m.shader_slots).Count -eq 19) 'Missing exact endpoint or ray slots'
    $seen=@{};foreach($s in $m.shader_slots){
        $k=[int]$s.id
        Check ($known.ContainsKey($k) -and -not $seen.ContainsKey($k) -and $known[$k] -eq [int]$s.cue -and
            [long]$s.bytes -gt 0 -and $s.dxil_sha256 -cmatch '^[0-9a-f]{64}$') 'Unbound DXIL slot or digest'
        $seen[$k]=1
    }
}
function Assert-Identity([string[]]$lines,$m){
    $rx=One $lines ('^NW23_IDENTITY=package:'+$m.package+' sidecar:'+$m.sidecar_sha256+' cues:15 shaders:(\d+) boxes:(\d+)$') 'Wrong embedded Common/DXR identity'
    $count=0;$boxCount=0;foreach($c in $m.cases){$count+=@($c.ray_slots).Count;$boxCount+=[int]$c.as_world_bounds+[int]$c.as_partition_cut_bounds}
    Check ([long]$rx.Groups[1].Value -eq $count -and [long]$rx.Groups[2].Value -eq $boxCount) 'Invalid DXR shader/bounds inventory'
    $routes=@($lines -clike 'NW23_CUE_ROUTE=*')
    Check ($routes.Count -eq $m.cases.Count) 'Missing compiled DXR route inventory'
    foreach($c in $m.cases){
        Check ($routes[[int]$c.index] -ceq "NW23_CUE_ROUTE=cue:$($c.index) route:$($c.ray_route)") 'Compiled DXR route differs from the sealed plan'
    }
}
function Actual-Route($m,[int]$cue,[string]$mode){
    if($mode -ceq 'dxr'){return [string]$m.cases[$cue].ray_route}
    return 'common'
}
function AS-Stats([string[]]$lines,$m,[string]$mode){
    $as=@($lines -clike 'NW23_AS_*')
    if($mode -ceq 'common'){Check ($as.Count -eq 0) 'Common reported DXR AS work';return [ordered]@{backend='common';cold_builds=0;per_frame=0;per_cut=0}}
    $s=One $as '^NW23_AS_SUMMARY=builds:(\d+) bound_cues:(\d+) per_frame:0 per_cut:0 retained_bytes:(\d+) peak_bytes:(\d+)$' 'Missing actual AS build summary'
    $n=[int]$s.Groups[1].Value;$bound=[int]$s.Groups[2].Value;$bytes=[long]$s.Groups[3].Value;$peak=[long]$s.Groups[4].Value
    Check ($n -in (1..15) -and $bound -in ($n..15) -and $bytes -gt 0 -and $peak -ge $bytes -and $as.Count -eq 16+$n) 'Invalid AS inventory'
    $builds=@{}; $cueMap=@{}; $frequency=0L
    foreach($l in $as){
        if($l.StartsWith('NW23_AS_GPU=')){
            Check ($l -cmatch '^NW23_AS_GPU=build:(\d+) owner_cue:(\d+) primitives:(\d+) blas_begin:(\d+) blas_end:(\d+) tlas_begin:(\d+) tlas_end:(\d+) frequency:(\d+)$') 'Malformed GPU AS query'
            $id,$owner,$prim=[int]$Matches[1],[int]$Matches[2],[long]$Matches[3]
            $a,$b,$c,$d,$hz=[long]$Matches[4],[long]$Matches[5],[long]$Matches[6],[long]$Matches[7],[long]$Matches[8]
            Check ($id -lt $n -and -not $builds.ContainsKey($id) -and $owner -lt 15 -and $prim -gt 0 -and
                $a -le $b -and $b -le $c -and $c -le $d -and $hz -gt 0 -and ($frequency -eq 0 -or $frequency -eq $hz)) 'Invalid or duplicated AS query range'
            $frequency=$hz
            $builds[$id]=[ordered]@{id=$id;owner=$owner;primitives=$prim;blas_ms=1000.0*($b-$a)/$hz;tlas_ms=1000.0*($d-$c)/$hz;gpu_ticks=@($a,$b,$c,$d)}
        } elseif($l.StartsWith('NW23_AS_CUE=')){
            Check ($l -cmatch '^NW23_AS_CUE=cue:(\d+) build:(none|\d+) primitives:(\d+)$') 'Malformed cue-to-AS mapping'
            $i,$id,$prim=[int]$Matches[1],$Matches[2],[long]$Matches[3]
            Check ($i -lt 15 -and -not $cueMap.ContainsKey($i)) 'Invalid or repeated AS cue'
            $cueMap[$i]=[ordered]@{index=$i;build=$id;primitives=$prim}
        } elseif(-not $l.StartsWith('NW23_AS_SUMMARY=')){throw 'NW23: Unknown AS receipt'}
    }
    Check ($builds.Count -eq $n -and $cueMap.Count -eq 15) 'Incomplete AS build or cue rows'
    $hits=0;$groups=@{};$ids=@{}
    foreach($i in 0..14){$q=$cueMap[$i];$case=$m.cases[$i]
        Check ($q.primitives -eq ([int]$case.as_world_bounds+[int]$case.as_partition_cut_bounds)) 'Device primitive count differs from sealed scene'
        if($q.build -ceq 'none'){
        Check (@($m.cases[$i].ray_slots).Count -eq 0 -and $q.primitives -eq 0) 'Missing AS for a ray cue'
    }else{
        $id=[int]$q.build;Check ($builds.ContainsKey($id) -and $q.primitives -eq $builds[$id].primitives) 'AS cue not backed by reported GPU build'
        $group=[int]$case.as_static_group
        if($groups.ContainsKey($group)){Check ($groups[$group] -eq $id) 'Identical static geometry rebuilt'}else{$groups[$group]=$id}
        if($ids.ContainsKey($id)){Check ($ids[$id] -eq $group) 'Incompatible geometry reuses AS'}else{$ids[$id]=$group}
        $hits++
    }}
    foreach($b in $builds.Values){Check ($cueMap[$b.owner].build -ceq [string]$b.id) 'AS owner/cue mapping disagrees'}
    Check ($hits -eq $bound) 'AS bound count disagrees'
    return [ordered]@{backend='dxr';cold_builds=$n;bound_cues=$bound;per_frame=0;per_cut=0;retained_bytes=$bytes;peak_bytes=$peak;
        gpu_frequency=$frequency;builds=@(foreach($i in 0..($n-1)){$builds[$i]});cues=@(foreach($i in 0..14){$cueMap[$i]})}
}
function Native([string[]]$lines,$m,[string]$mode){
    Check (@($lines -clike 'NW23_BACKEND=*').Count -eq 1) 'Ambiguous actual backend'
    $null=One $lines ("^NW23_BACKEND=requested:"+$mode+" actual:"+$mode+"$") 'Requested backend did not execute'
    if($mode -ceq 'dxr'){
        Check (@($lines -clike 'NW23_DXR_CAPABILITY=*').Count -eq 1) 'Ambiguous DXR capability telemetry'
        $null=One $lines '^NW23_DXR_CAPABILITY=sm65:1 tier11:1 device5:1 actual:1 forced_mask:0$' 'Native Tier 1.1 SM6.5 was not selected'
    }else{Check (@($lines -cmatch '^NW23_DXR_CAPABILITY=.* actual:1 ').Count -eq 0) 'Common reported a real DXR backend'}
    $g=One $lines ('^NW21_NATIVE=tick:\d+ render:3840x2160 output_rgba32f_bytes:132710400 display:3840x2160 backbuffer:3840x2160 buffer_count:[1-9]\d* dxgi_source:3840x2160 client:3840x2160 per_monitor_dpi:[1-9]\d* monitor:(-?\d+),(-?\d+),(-?\d+),(-?\d+) monitor_contains_client:1 native_extent:1 presented:[1-9]\d* package_sha256:'+$m.package+'$') 'Missing native visible 3840x2160 presentation'
    $bounds=($g.Groups[1].Value,$g.Groups[2].Value,$g.Groups[3].Value,$g.Groups[4].Value) -join ','
    Check (([long]$g.Groups[3].Value-[long]$g.Groups[1].Value -eq 3840) -and
           ([long]$g.Groups[4].Value-[long]$g.Groups[2].Value -eq 2160)) 'Desktop not 3840x2160'
    $a=One $lines '^NW21_ADAPTER=vendor:10DE device:([0-9A-Fa-f]{4}) name:"([^"]{1,100})" driver:([0-9.]+) software:0 dedicated_capacity_bytes:(\d+) package_plan_bytes:(\d+) engine_live_resource_bytes:(\d+)$' 'Missing physical NVIDIA driver identity'
    Check ($a.Groups[2].Value -match '\bRTX\s+5070\s+Ti\b') 'This physical comparison is for RTX 5070 Ti'
    $d=One $lines '^NW21_MONITOR=device:(\\\\\.\\DISPLAY\d+) primary:[01] bounds:(-?\d+,-?\d+,-?\d+,-?\d+)$' 'Missing Windows monitor identity'
    Check ($d.Groups[2].Value -ceq $bounds) 'Monitor changed within the process'
    $signature=$a.Groups[1].Value+'/'+$a.Groups[3].Value+'/'+$d.Groups[1].Value+'/'+$bounds
    if($null -eq $script:deviceSignature){$script:deviceSignature=$signature}
    Check ($signature -ceq $script:deviceSignature) 'Adapter, driver or display changed between arms'
    $mem=One $lines '^NW21_DXGI_LOCAL=(?:unavailable|process_usage_bytes:(\d+) process_budget_bytes:(\d+))$' 'Missing explicit DXGI local memory observation/disposition'
    $usage=$null;$budget=$null
    if($mem.Groups[1].Success){$usage=[long]$mem.Groups[1].Value;$budget=[long]$mem.Groups[2].Value}
    return [ordered]@{gpu='RTX 5070 Ti';local_process_usage_bytes=$usage;local_process_budget_bytes=$budget;vendor='10DE';device=$a.Groups[1].Value;driver=$a.Groups[3].Value;monitor=$d.Groups[1].Value;
        bounds=$bounds;dedicated_bytes=[long]$a.Groups[4].Value;package_plan_bytes=[long]$a.Groups[5].Value;engine_live_bytes=[long]$a.Groups[6].Value}
}
function Read-Hashes([string[]]$lines,$m,[int[]]$requested,[string]$mode){
    $rows=@($lines -clike 'NW23_HASH=*')
    Check ($rows.Count -eq $requested.Length) 'Wrong full-frame count'
    $hashes=[Collections.Generic.List[string]]::new()
    for($i=0;$i -lt $rows.Count;$i++){
        Check ($rows[$i] -cmatch '^NW23_HASH=cue:(\d+) index:(\d+) tick:(\d+) rgba8:([0-9a-f]{64}) backend:(common|dxr) dxr_dispatches:(\d+) route:(common|world|partition-fine|partition-broad)$') 'Malformed full-frame row'
        $cue,$index,$tick,$hash,$backend,$count,$route=[int]$Matches[1],[int]$Matches[2],[int]$Matches[3],$Matches[4],$Matches[5],[int]$Matches[6],$Matches[7]
        $actualCue=Select-Cue $m $requested[$i];$ray=0
        if($mode -ceq 'dxr'){$ray=@($m.cases[$actualCue].ray_slots).Count}
        Check ($cue -eq $actualCue -and $index -eq $i -and $tick -eq $requested[$i] -and
            $backend -ceq $mode -and $count -eq $ray -and $route -ceq (Actual-Route $m $actualCue $mode)) 'Wrong actual cue, sequence, backend or route for hash'
        $hashes.Add($hash)
    }
    return ,$hashes.ToArray()
}
function Compare-Hashes($m,[string[]]$common,[string[]]$dxr,$summary){
    $good=[Collections.Generic.List[int]]::new(); $off=0
    $firstByTick=@{};$unstable=@{}
    foreach($c in $m.cases){foreach($tick in $c.parity){
        $k=[int]$tick
        if($firstByTick.ContainsKey($k)){
            $j=$firstByTick[$k];if($common[$j] -cne $common[$off] -or $dxr[$j] -cne $dxr[$off]){$unstable[$k]=1}
        }else{$firstByTick[$k]=$off}
        $off++
    }}
    Check ($off -eq $common.Length -and $off -eq $dxr.Length) 'Incomplete parity sequence'
    $off=0
    foreach($c in $m.cases){
        $n=@($c.parity).Count; $first=if($c.begin -gt 0){2}else{1}; $diff=[Collections.Generic.List[object]]::new()
        $baseStable=$common[$off+$first] -ceq $common[$off+$n-1]
        $dxrStable=$dxr[$off+$first] -ceq $dxr[$off+$n-1]
        for($i=0;$i -lt $n;$i++){if($common[$off+$i] -cne $dxr[$off+$i]){
            $diff.Add([ordered]@{index=$i;tick=$c.parity[$i];common=$common[$off+$i];dxr=$dxr[$off+$i]})
        }}
        $unstableTicks=@($c.parity | Where-Object {$unstable.ContainsKey([int]$_)} | Select-Object -Unique)
        $pass=$baseStable -and $dxrStable -and $diff.Count -eq 0 -and $unstableTicks.Count -eq 0
        $summary.Add([ordered]@{kind='parity';cue=$c.index;frames=$n;exact=$pass;dxr_route=$c.ray_route;common_reentry=$baseStable;
                dxr_reentry=$dxrStable;unstable_ticks=$unstableTicks;differences=$diff.ToArray()})
        if($pass){$good.Add([int]$c.index)}
        $off+=$n
    }
    Check ($off -eq $common.Length -and $off -eq $dxr.Length) 'Incomplete parity sequence'
    return ,$good.ToArray()
}
function Stage-Times([string[]]$lines,$m,[int[]]$requested,[string]$mode,[string]$visit){
    $ordered=[ordered]@{}; $markers=@($lines -clike 'NW23_WARM=*'); $j=0; $frames=@{}
    foreach($tick in $requested){
        $key=[string]$tick;$cue=Select-Cue $m $tick; $rays=0
        if($mode -ceq 'dxr'){$rays=@($m.cases[$cue].ray_slots).Count}
        Check (-not $ordered.Contains($key)) 'Duplicate GPU tick request'
        $ordered[$key]=$m.cases[$cue]; $frames[$key]=@{}
        for($i=0;$i -lt 9;$i++){
            $measured=[int]($i -ge 2)
            Check ($j -lt $markers.Count -and $markers[$j] -ceq "NW23_WARM=cue:$cue tick:$tick index:$i measured:$measured backend:$mode dxr_dispatches:$rays route:$(Actual-Route $m $cue $mode)") 'Incorrect measured frame or actual DXR disposition'
            $j++
        }
    }
    Check ($j -eq $markers.Count) 'Unrequested warm markers'
    $seen=@{}; $frequency=0L
    foreach($line in ($lines -clike 'NW_GPU_STAGE_V1=*')){
        Check ($line -cmatch '^NW_GPU_STAGE_V1=(\d+),(\d+),(frame|dispatch|display_dispatch|display_copy),(\d+),(\d+),(\d+),(\d+),(\d+),(\d+)$') 'Malformed GPU timestamp'
        $frame,$tk,$kind,$pc,$slot,$action,$a,$b,$hz=[long]$Matches[1],$Matches[2],$Matches[3],$Matches[4],$Matches[5],$Matches[6],[long]$Matches[7],[long]$Matches[8],[long]$Matches[9]
        Check ($ordered.Contains($tk) -and $tk -ceq $action -and $b -ge $a -and $hz -gt 0 -and
            ($frequency -eq 0 -or $frequency -eq $hz)) 'Invalid GPU timestamp identity'
        $frequency=$hz
        if(-not $frames[$tk].ContainsKey($frame)){
            Check (-not $seen.ContainsKey($frame)) 'GPU frame was assigned to multiple ticks'
            $seen[$frame]=$tk;$frames[$tk][$frame]=@{}
        }
        $key="$kind/$pc/$slot";$cell=$frames[$tk][$frame]
        Check (-not $cell.ContainsKey($key)) 'Repeated GPU stage in one frame'
        $cell[$key]=@($a,$b)
    }
    $result=@{}; $prev=-1L
    foreach($tk in $ordered.Keys){
        $c=$ordered[$tk];$wanted=[ordered]@{'frame/4294967295/0'='frame'}
        foreach($s in $c.schedule){$wanted["dispatch/$($s.instruction)/$($s.shader)"]=[string]$s.entry}
        $wanted["display_dispatch/$($c.present)/0"]='display_dispatch';$wanted["display_copy/$($c.present)/0"]='display_copy'
        $samples=@{};foreach($s in $wanted.Keys){$samples[$s]=[Collections.Generic.List[double]]::new()}
        $all=@($frames[$tk].Keys | Sort-Object)
        Check ($all.Count -eq 9) 'Missing warm GPU frame'
        for($i=0;$i -lt 9;$i++){
            $f=[long]$all[$i]; $row=$frames[$tk][$f]
            Check ($f -gt $prev -and $row.Count -eq $wanted.Count -and $row.ContainsKey('frame/4294967295/0')) 'Foreign GPU schedule'
            $prev=$f; $span=$row['frame/4294967295/0']; Check ($span[1] -gt $span[0]) 'Empty whole-frame timestamp span'
            foreach($s in $wanted.Keys){
                Check ($row.ContainsKey($s)) 'Missing GPU stage'
                $bounds=$row[$s]
                Check ($bounds[0] -ge $span[0] -and $bounds[1] -le $span[1]) 'Stage outside GPU frame'
                if($i -ge 2){$samples[$s].Add(1000.0*($bounds[1]-$bounds[0])/$frequency)}
            }
        }
        foreach($s in $wanted.Keys){
            $stats=Stats $samples[$s].ToArray()
            $result["$tk/$s"]=[ordered]@{kind='gpu_timestamp_ms';cue=$c.index;tick=[int]$tk;arm=$visit;backend=$mode;
                stage=$s;entry=$wanted[$s];clock_hz=$frequency;stats=$stats}
        }
    }
    return $result
}
function Pair-Stages($rounds,$summary){
    foreach($key in @($rounds.A1.Keys | Sort-Object)){
        foreach($visit in @('B1','B2','A2')){Check ($rounds[$visit].ContainsKey($key)) 'Missing GPU comparison counterpart'}
        $base=$rounds.A1[$key]; $a1=$base.stats.p50_ms; $b1=$rounds.B1[$key].stats.p50_ms
        $b2=$rounds.B2[$key].stats.p50_ms; $a2=$rounds.A2[$key].stats.p50_ms
        $p1=if($a1 -gt 0){100*($a1-$b1)/$a1}else{$null}
        $p2=if($a2 -gt 0){100*($a2-$b2)/$a2}else{$null}
        $summary.Add([ordered]@{kind='paired_gpu_medians';cue=$base.cue;tick=$base.tick;stage=$base.stage;entry=$base.entry;
            common1_ms=$a1;dxr1_ms=$b1;dxr2_ms=$b2;common2_ms=$a2;gain_ab_percent=$p1;gain_ba_percent=$p2})
    }
}
function Cadence([string[]]$lines,$m,[string]$mode){
    $null=One $lines ('^NW20_AUDIO_FORMAT=NWAS4 NW20_SCORE_SHA256='+$ScoreSha+'$') 'Wrong playback soundtrack'
    $e=One $lines '^NW20_PLAYBACK=natural tick:(\d+) visible_cues:15 coda:0 presentation_end_tick:10368023 closing_caption_presented:1$' 'Playback did not finish through the caption'
    Check ([long]$e.Groups[1].Value -ge $EndTick) 'Natural report before film endpoint'
    $null=One $lines '^NW20_LAST_CUE=14 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0$' 'Incomplete or discontinuous audio'
    $h=One $lines '^NW21_CADENCE=app_present_return qpc_frequency:(\d+) count:(\d+)$' 'Missing app-side Present return clock'
    $freq=[long]$h.Groups[1].Value; $expect=[int]$h.Groups[2].Value
    Check ($freq -gt 0 -and $expect -gt 15 -and $expect -le 262144) 'Invalid app clock or sample count'
    $startRows=@($lines -clike 'NW20_PRESENTED_CUE=*');$backendRows=@($lines -clike 'NW23_PLAY_CUE=*')
    Check ($startRows.Count -eq 15 -and $backendRows.Count -eq 15) 'Incomplete visible/actual backend cue coverage'
    $begins=@{}
    for($i=0;$i -lt 15;$i++){
        $c=$m.cases[$i]
        $label=if($i -eq 14 -and $c.name -ceq 'c_outro'){'; outro'}else{[string]$c.name}
        $rx='^NW20_PRESENTED_CUE=cue:'+$i+' name:"'+[regex]::Escape($label)+'" tick:(\d+)$'
        $x=[regex]::Match($startRows[$i],$rx)
        Check ($x.Success) 'Wrong visible cue name or order'
        $t=[long]$x.Groups[1].Value; $rays=0
        if($mode -ceq 'dxr'){$rays=@($c.ray_slots).Count}
        Check ($t -ge $c.begin -and $t -lt $c.end -and ($i -ne 0 -or $t -eq 0)) 'Visible cue outside authored interval'
        Check ($backendRows[$i] -ceq "NW23_PLAY_CUE=cue:$i tick:$t backend:$mode dxr_dispatches:$rays route:$(Actual-Route $m $i $mode)") 'Missing actual first successful ray frame of cue'
        $begins[$i]=$t
    }
    $oldCue=-1;$oldTick=-1L;$oldQpc=0L; $count=0
    $cells=@{};$all=[Collections.Generic.List[double]]::new();$cuts=[Collections.Generic.List[object]]::new()
    foreach($line in ($lines -clike 'NW21_APP_PRESENT=*')){
        Check ($line -cmatch '^NW21_APP_PRESENT=(\d+),(\d+),(\d+)$') 'Malformed app Present return'
        $tick,$cue,$qpc=[long]$Matches[1],[int]$Matches[2],[long]$Matches[3]
        Check ($cue -ge $oldCue -and $cue -le $oldCue+1 -and $cue -lt 15 -and $tick -gt $oldTick -and $qpc -gt $oldQpc -and
            $tick -ge $m.cases[$cue].begin -and $tick -lt $m.cases[$cue].end) 'Invalid app return or missing cue transition'
        if(-not $cells.ContainsKey($cue)){$cells[$cue]=[Collections.Generic.List[double]]::new()}
        if($count -gt 0){
            $ms=1000.0*($qpc-$oldQpc)/$freq; $all.Add($ms)
            if($cue -eq $oldCue){$cells[$cue].Add($ms)}
            else{Check ($tick -eq $begins[$cue]) 'Cut pacing and visible receipt disagree';$cuts.Add([ordered]@{from=$oldCue;to=$cue;tick=$tick;interval_ms=$ms})}
        }
        $oldTick=$tick;$oldCue=$cue;$oldQpc=$qpc;$count++
    }
    Check ($count -eq $expect -and $cells.Count -eq 15 -and $cuts.Count -eq 14) 'Incomplete raw app return cadence'
    return [ordered]@{kind='app_present_return_ms';backend=$mode;physical_scanout=$false;qpc_hz=$freq;returns=$count;
        whole_film=(Stats $all.ToArray());cuts=$cuts.ToArray();per_cue=@(foreach($i in 0..14){[ordered]@{cue=$i;name=$m.cases[$i].name;route=(Actual-Route $m $i $mode);within_cue=(Stats $cells[$i].ToArray())}})}
}
function Select-PlayerEvents([string[]]$lines){
    # Closed, case-sensitive receipts only. Keep the actual route on native
    # hash, warm and playback rows, and never write raw player output.
    $route='(?:backend:common dxr_dispatches:0 route:common|backend:dxr dxr_dispatches:[12] route:(?:world|partition-fine|partition-broad))'
    $allowed=@(
        'NW_GPU_STAGE_V1=[0-9]+,[0-9]+,(?:frame|dispatch|display_dispatch|display_copy)(?:,[0-9]+){6}',
        'NW21_APP_PRESENT=[0-9]+,[0-9]+,[0-9]+',
        'NW21_CADENCE=app_present_return qpc_frequency:[0-9]+ count:[0-9]+',
        ('NW23_(?:HASH=cue:[0-9]+ index:[0-9]+ tick:[0-9]+ rgba8:[0-9a-f]{64}|WARM=cue:[0-9]+ tick:[0-9]+ index:[0-9]+ measured:[01]|PLAY_CUE=cue:[0-9]+ tick:[0-9]+) '+$route),
        'NW23_DXR_CAPABILITY=sm65:[01] tier11:[01] device5:[01] actual:[01] forced_mask:[01]'
    )
    $pattern='\A(?:'+($allowed -join '|')+')\z'
    return ,([string[]]@($lines -cmatch $pattern))
}
function Select-StartupFailures([string[]]$lines){
    # The child may fail before any frame. Retain at most four closed records;
    # never copy stderr text or arbitrary diagnostic values.
    $phase='(?:root|pso|display_root|display_pso|capability|as_(?:setup|query|query_readback|aabb_upload|parent_upload|parent_table|blas|instance_upload|tlas|scratch|submit))'
    $op='(?:layout|serialize|serialized_blob|create|object|create_compute_pipeline|check_shader_model|check_options5|query_device5|query_list4|reset_allocator|reset_list|close_list|signal|retire|timestamp_frequency|create_query_heap|extent|allocation_info|create_resource|map_upload|prebuild|gpu_address|mapped_pointer|map_readback|timestamp_order)'
    $pattern='\ANW23_STARTUP_FAILURE=phase:'+$phase+' op:'+$op+' id:[0-9]{1,10} exit:(?:22|24|33|34|41|42|50|51|52|60|61) hr:(?:na|0x[0-9A-F]{8}) removed:(?:na|0x[0-9A-F]{8})\z'
    return ,([string[]]@($lines -cmatch $pattern | Select-Object -First 4))
}
function Reject([scriptblock]$test,[string]$why){
    $rejected=$false
    try { $null=& $test } catch { if(-not $_.Exception.Message.StartsWith('NW23:')){throw};$rejected=$true }
    Check $rejected $why
}
function Test-Collector {
    $q=Stats @(16,25,33,50);Check ($q.p50_ms -eq 25 -and $q.p95_ms -eq 50 -and $q.at_least_25ms -eq 3) 'Nearest-rank/count self-test'
    $z='a'*64;$cases=@();$selected=[Collections.Generic.List[int]]::new()
    $common=[Collections.Generic.List[string]]::new();$dxr=[Collections.Generic.List[string]]::new()
    $play=[Collections.Generic.List[string]]::new();$aRows=[Collections.Generic.List[string]]::new()
    foreach($i in 0..14){
        $b=100*$i;$end=if($i -eq 14){$EndTick}else{$b+100};$t=$b+42
        $list=@();if($i -gt 0){$list+=($b-1)};$list+=@($b,$t,($end-1));if($i -lt 14){$list+=$end};$list+=$t
        $name=if($i -eq 14){'c_outro'}else{"c_$i"};$label=if($i -eq 14){'; outro'}else{$name}
        $slots=@($i+1);if($i -lt 4){$slots+=16+$i}
        $stages=@(foreach($s in $slots){[pscustomobject]@{instruction=$s;shader=$s;entry='CSMain'}})
        $cases+=[pscustomobject]@{index=$i;name=$name;begin=$b;end=$end;ray_slots=$slots;as_static_group=0;as_world_bounds=3;as_partition_cut_bounds=0;schedule=$stages;present=100;ray_route='world';parity=$list;points=@([pscustomobject]@{tick=$t;repeats=9})}
        foreach($p in $list){$selected.Add($p)}
        $play.Add("NW20_PRESENTED_CUE=cue:$i name:""$label"" tick:$b");$play.Add("NW23_PLAY_CUE=cue:$i tick:$b backend:dxr dxr_dispatches:$($slots.Count) route:world")
        $play.Add("NW21_APP_PRESENT=$b,$i,$(1000+$b)");$play.Add("NW21_APP_PRESENT=$($b+33),$i,$(1033+$b)")
        $aRows.Add("NW23_AS_CUE=cue:$i build:0 primitives:3")
    }
    $m=[pscustomobject]@{schema='nw23.dxr.comparison.v1';release=$true;package=$CommonSha;score=$ScoreSha;
        sidecar_sha256=$z;collector_sha256=$z;exe_sha256=$z;head=('f'*40);revision=('0'*40);tree=('1'*40);extent=@(3840,2160);cases=$cases;shader_slots=@(foreach($c in $cases){foreach($k in $c.ray_slots){[pscustomobject]@{id=$k;cue=$c.index;bytes=500;dxil_sha256=$z}}})}
    Validate-Manifest $m;$m.cases[0].points[0].repeats=5;Reject {Validate-Manifest $m} 'Accepted unmeasured repeat count';$m.cases[0].points[0].repeats=9
    $inventory=@("NW23_IDENTITY=package:$CommonSha sidecar:$z cues:15 shaders:19 boxes:45")+
        @(foreach($c in $m.cases){"NW23_CUE_ROUTE=cue:$($c.index) route:world"})
    Assert-Identity $inventory $m
    Reject {Assert-Identity ($inventory -creplace 'cue:3 route:world','cue:3 route:partition-fine') $m} 'Accepted the wrong actual scene route'
    Reject {Assert-Identity @("NW23_IDENTITY=package:$CommonSha sidecar:$z cues:15 shaders:18 boxes:45") $m} 'Accepted wrong shader inventory'
    $aRows.Add('NW23_AS_GPU=build:0 owner_cue:0 primitives:3 blas_begin:100 blas_end:100 tlas_begin:100 tlas_end:103 frequency:1000')
    $aRows.Add('NW23_AS_SUMMARY=builds:1 bound_cues:15 per_frame:0 per_cut:0 retained_bytes:400 peak_bytes:800')
    $cold=AS-Stats $aRows.ToArray() $m 'dxr';Check ($cold.builds[0].tlas_ms -eq 3 -and $cold.bound_cues -eq 15) 'Cold AS self-test'
    Reject {AS-Stats ($aRows.ToArray() -replace 'per_cut:0','per_cut:1') $m 'dxr'} 'Accepted hidden per-cut re-build'
    Reject {AS-Stats $aRows.ToArray() $m 'common'} 'Accepted DXR work in Common'
    $geometry=@('NW21_DXGI_LOCAL=unavailable','NW23_BACKEND=requested:dxr actual:dxr','NW23_DXR_CAPABILITY=sm65:1 tier11:1 device5:1 actual:1 forced_mask:0',"NW21_NATIVE=tick:0 render:3840x2160 output_rgba32f_bytes:132710400 display:3840x2160 backbuffer:3840x2160 buffer_count:2 dxgi_source:3840x2160 client:3840x2160 per_monitor_dpi:96 monitor:-3840,0,0,2160 monitor_contains_client:1 native_extent:1 presented:1 package_sha256:$CommonSha",
        'NW21_ADAPTER=vendor:10DE device:2C05 name:"NVIDIA GeForce RTX 5070 Ti" driver:32.0.1 software:0 dedicated_capacity_bytes:1000 package_plan_bytes:500 engine_live_resource_bytes:350','NW21_MONITOR=device:\\.\DISPLAY2 primary:0 bounds:-3840,0,0,2160')
    $dev=Native $geometry $m 'dxr';Check ($dev.driver -eq '32.0.1') 'Native identity self-test'
    Reject {Native ($geometry -replace 'actual:dxr','actual:common') $m 'dxr'} 'Fallback mislabeled as DXR'
    Reject {Native ($geometry -replace 'backbuffer:3840x2160','backbuffer:1920x1080') $m 'dxr'} 'Accepted upscaled presentation'
    Reject {Native ($geometry -replace 'DISPLAY2','DISPLAY1') $m 'dxr'} 'Changed physical display between arms'
    $ticks=$selected.ToArray()
    for($i=0;$i -lt $ticks.Count;$i++){
        $tk=$ticks[$i];$c=Select-Cue $m $tk;$r=@($m.cases[$c].ray_slots).Count
        $common.Add("NW23_HASH=cue:$c index:$i tick:$tk rgba8:$z backend:common dxr_dispatches:0 route:common")
        $dxr.Add("NW23_HASH=cue:$c index:$i tick:$tk rgba8:$z backend:dxr dxr_dispatches:$r route:world")
    }
    $l=Read-Hashes $common.ToArray() $m $ticks 'common';$r=Read-Hashes $dxr.ToArray() $m $ticks 'dxr'
    Reject {Read-Hashes ($dxr.ToArray() -replace 'backend:dxr','backend:common') $m $ticks 'dxr'} 'Accepted fallback on hash run'
    Reject {Read-Hashes $dxr.ToArray()[1..($ticks.Count-1)] $m $ticks 'dxr'} 'Accepted missing boundary'
    $out=[Collections.Generic.List[object]]::new();$ok=Compare-Hashes $m $l $r $out
    Check ($ok.Length -eq 15) 'Rejected exact frame parity';$r[1]='f'*64;$out.Clear()
    $ok=Compare-Hashes $m $l $r $out;Check ($ok.Length -eq 14 -and -not $out[0].dxr_reentry -and $out[0].differences.Length -eq 1) 'Mismatch did not isolate cue and block timing'
    $gpu=[Collections.Generic.List[string]]::new()
    foreach($i in 0..8){
        $a=1000+100*$i;$b=$a+20
        foreach($id in @('frame,4294967295,0','dispatch,1,1','dispatch,16,16','display_dispatch,100,0','display_copy,100,0')){
            $gpu.Add("NW_GPU_STAGE_V1=$i,42,$id,42,$a,$b,1000")
        }
        $gpu.Add("NW23_WARM=cue:0 tick:42 index:$i measured:$([int]($i -ge 2)) backend:dxr dxr_dispatches:2 route:world")
    }
    $measured=Stage-Times $gpu.ToArray() $m @(42) 'dxr' 'B1'
    $f=$measured['42/frame/4294967295/0'];Check ($f.stats.samples -eq 7 -and $f.stats.p50_ms -eq 20) 'Warm GPU stage self-test'
    $paired=[Collections.Generic.List[object]]::new();Pair-Stages @{A1=$measured;A2=$measured;B1=$measured;B2=$measured} $paired
    Check ($paired.Count -eq 5 -and $paired[0].gain_ab_percent -eq 0) 'Paired order self-test'
    Reject {Stage-Times $gpu.ToArray()[1..($gpu.Count-1)] $m @(42) 'dxr' 'B1'} 'Accepted missing frame stage'
    Reject {Stage-Times ($gpu.ToArray() -replace 'dispatch,16,16','dispatch,1,1') $m @(42) 'dxr' 'B1'} 'Accepted duplicate stage'
    $play.Add("NW20_AUDIO_FORMAT=NWAS4 NW20_SCORE_SHA256=$ScoreSha")
    $play.Add("NW20_PLAYBACK=natural tick:$EndTick visible_cues:15 coda:0 presentation_end_tick:$EndTick closing_caption_presented:1")
    $play.Add('NW20_LAST_CUE=14 AUDIO_UNDERRUNS=0 AUDIO_CLOCK_DISCONTINUITIES=0');$play.Add('NW21_CADENCE=app_present_return qpc_frequency:1000 count:30')
    $av=Cadence $play.ToArray() $m 'dxr';Check ($av.cuts.Length -eq 14 -and $av.per_cue[14].within_cue.p50_ms -eq 33 -and
        $av.whole_film.samples -eq 29 -and $av.cuts[0].interval_ms -eq 67) 'Playback or cut QPC self-test'
    Reject {Cadence ($play.ToArray() -replace 'AUDIO_UNDERRUNS=0','AUDIO_UNDERRUNS=1') $m 'dxr'} 'Accepted audio discontinuity'
    Reject {Cadence ($play.ToArray() -replace 'closing_caption_presented:1','closing_caption_presented:0') $m 'dxr'} 'Accepted missing caption'
    Reject {Cadence ($play.ToArray() -replace 'backend:dxr','backend:common') $m 'dxr'} 'Accepted playback DXR fallback'
    # Use the same typed fixtures consumed by the actual parity/timing/player
    # validators above; the archive should not discard their physical evidence.
    $hashRow=$dxr[0];$warmRow=$gpu[5];$playRow=$play[1]
    $archiveRows=@($common[0],$hashRow,($hashRow -creplace 'route:world$','route:partition-fine'),
        $warmRow,($warmRow -creplace 'route:world$','route:partition-broad'),$playRow,
        ($playRow -creplace 'backend:dxr dxr_dispatches:2 route:world$','backend:common dxr_dispatches:0 route:common'),
        $gpu[0],$play[2],$play[$play.Count-1],$geometry[2])
    $spoofs=@(
        ($hashRow -creplace ' route:world$',''),
        ($hashRow -creplace 'route:world$','route:unknown'),
        ($hashRow -creplace 'route:world$','route:common'),
        ($hashRow -creplace 'dxr_dispatches:2','dxr_dispatches:0'),
        ($hashRow -creplace 'rgba8:[a-f0-9]{64}','rgba8:not-a-hash'),
        ($common[0] -creplace 'dxr_dispatches:0','dxr_dispatches:1'),
        ($warmRow -creplace 'route:world$','route:World'),
        ($warmRow -creplace 'measured:0','measured:2'),
        ($playRow+' detail:private-data'),
        ($playRow+[char]10+'raw stderr'),
        ('untrusted prefix '+$playRow),
        'NW_PLAYER_DIAGNOSTICS=["private stderr"]',
        'C:\Users\private-name\Desktop\source'
    )
    $archived=Select-PlayerEvents ($archiveRows+$spoofs)
    Check ($archived -is [string[]] -and $archived.Length -eq $archiveRows.Count -and
           ($archived -join '|') -ceq ($archiveRows -join '|')) 'Archive dropped native route evidence or accepted a spoofed row'
    $rootFailure='NW23_STARTUP_FAILURE=phase:root op:serialize id:1 exit:41 hr:0x80070057 removed:0x00000000'
    $asFailure='NW23_STARTUP_FAILURE=phase:as_blas op:prebuild id:5 exit:33 hr:na removed:0x00000000'
    $badStartup=@(($rootFailure+' extra:path'),($rootFailure -creplace 'serialize','private'),
                  ($rootFailure -creplace '80070057','not_a_hr'),($rootFailure+[char]10+'raw stderr'),
                  ($asFailure -creplace 'exit:33','exit:0'), 'a local data path')
    $startup=Select-StartupFailures (@($rootFailure,$asFailure)+$badStartup)
    Check ($startup -is [string[]] -and ($startup -join '|') -ceq ($rootFailure+'|'+$asFailure)) 'Wrong closed native startup evidence'
    Check ((Select-StartupFailures (@($rootFailure)*10)).Length -eq 4) 'Unbounded native startup diagnostics'
    Write-Output 'NW23_POWERSHELL_SELFTEST=pass hardware:not_run'
}
function Invoke-Player([string]$tag,[string[]]$argv){
    $stdout=Join-Path $privateTemp "$tag.stdout";$stderr=Join-Path $privateTemp "$tag.stderr"
    Write-Host "Running $tag"
    $started=[Diagnostics.Stopwatch]::StartNew()
    # Keep the original Process handle. Windows PowerShell 5.1's Start-Process wrapper can lose
    # a short-lived child's exit code. Drain both pipes asynchronously to avoid pipe deadlock.
    $info=[Diagnostics.ProcessStartInfo]::new()
    $info.FileName=$exe;$info.WorkingDirectory=$PSScriptRoot;$info.UseShellExecute=$false;$info.CreateNoWindow=$true
    $info.RedirectStandardOutput=$true;$info.RedirectStandardError=$true
    foreach($arg in $argv){Check ($arg -cmatch '^(?:--[a-z0-9-]+|common|dxr|[0-9]+(?:,[0-9]+)*)$') 'Unexpected player argument'}
    $info.Arguments=$argv -join ' '
    $proc=[Diagnostics.Process]::new();$proc.StartInfo=$info
    $launched=$false;$outFile=$null;$errFile=$null;$drain=@()
    try {
        $outFile=[IO.FileStream]::new($stdout,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read,4096,$true)
        $errFile=[IO.FileStream]::new($stderr,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read,4096,$true)
        $launched=$proc.Start();Check $launched 'Could not start player';$null=$proc.Handle
        $drain=[Threading.Tasks.Task[]]@($proc.StandardOutput.BaseStream.CopyToAsync($outFile),$proc.StandardError.BaseStream.CopyToAsync($errFile))
        # Watch only the child we created; never invoke shell text or probe installed software.
        while(-not $proc.WaitForExit(300)){
            Check ($started.Elapsed.TotalMinutes -lt 30 -and (Get-Item -LiteralPath $stdout).Length -le 24MB -and
                  (Get-Item -LiteralPath $stderr).Length -le 1MB) 'Player timeout or output exceeded bound'
        }
        $code=$proc.ExitCode;Check ($code -is [int]) 'Player returned no numeric native exit code'
        Check ([Threading.Tasks.Task]::WaitAll($drain,15000)) 'Timed out draining child output'
        $outFile.Dispose();$errFile.Dispose()
        Check ((Get-Item -LiteralPath $stdout).Length -le 24MB -and (Get-Item -LiteralPath $stderr).Length -le 1MB) 'Oversized player receipt'
        $lines=[IO.File]::ReadAllLines($stdout)
        if(-not $VerifyBundle){
            # Export only closed-format numbers/enums from our executable. Never export arbitrary stderr,
            # environment, device paths, usernames, standalone frames, media, or the user's filesystem.
            [IO.File]::WriteAllLines((Join-Path $resultDir "$tag.events.txt"),(Select-PlayerEvents $lines),$utf8)
            $startupFailures=[string[]]@()
            if($code -ne 0){$startupFailures=Select-StartupFailures ([IO.File]::ReadAllLines($stderr))}
            $runs.Add([ordered]@{arm=$tag;exit_code=$code;process_wall_seconds=[Math]::Round($started.Elapsed.TotalSeconds,2);
                stderr_bytes=(Get-Item -LiteralPath $stderr).Length;startup_failures=$startupFailures})
        }
        Check ($null -ne $code -and $code -eq 0) ("Player stopped in "+$tag+" (exit "+$code+"); remaining arms not launched")
        return ,$lines
    }finally{
        try{
            if($launched -and -not $proc.HasExited){$proc.Kill();$null=$proc.WaitForExit(3000)}
            if($drain.Count){$null=[Threading.Tasks.Task]::WaitAll($drain,3000)}
        }finally{
            if($null -ne $outFile){$outFile.Dispose()};if($null -ne $errFile){$errFile.Dispose()};$proc.Dispose()
        }
    }
}
function Record-Device([string[]]$lines,$manifest,[string]$mode,[string]$visit){
    $dev=Native $lines $manifest $mode
    $cold=AS-Stats $lines $manifest $mode
    $receipts.Add([ordered]@{kind='hardware';arm=$visit;native=$dev;acceleration=$cold})
}
function Verify-Assets($m){
    Check ((Sha $PSCommandPath) -ceq $m.collector_sha256 -and (Sha $exe) -ceq $m.exe_sha256) 'Collector or comparison executable does not match seal'
    $lines=Invoke-Player 'verify-assets' @('--verify-dxr-assets')
    Assert-Identity $lines $m
    $root='NW23_ROOT_SERIALIZER=verified parameters:6 cost:11 hardware:not_run'
    Check (@($lines -ceq $root).Count -eq 1) 'Executable did not verify the serialized whole-film DXR root'
    $stop='NW23_DXR_ASSETS=verified hardware:not_run package_sha256:'+$m.package+' sidecar_sha256:'+$m.sidecar_sha256+' cues:15 shaders:19'
    Check (@($lines -ceq $stop).Count -eq 1) 'Executable did not verify both embedded payloads'
}
$script:deviceSignature=$null
Check (-not ($VerifyBundle -and $SelfTest)) 'Choose either self-test or bundle verification'
if($SelfTest){Test-Collector; return}
$manifestPath=Join-Path $PSScriptRoot 'nw23-dxr-manifest.json'
$exe=Join-Path $PSScriptRoot 'the-cube-nw23-dxr.exe'
$utf8=[Text.UTF8Encoding]::new($false)
$id=[guid]::NewGuid().ToString('N')
$privateTemp=Join-Path ([IO.Path]::GetTempPath()) "nw23-local-$id"
$null=[IO.Directory]::CreateDirectory($privateTemp)
$resultDir=Join-Path $privateTemp 'results';$zip=Join-Path $PSScriptRoot ("nw23-dxr-result-"+$id.Substring(0,12)+'.zip')
$receipts=[Collections.Generic.List[object]]::new();$runs=[Collections.Generic.List[object]]::new()
$evidence=[ordered]@{schema='nw23.dxr.physical-return.v1';complete=$false;physical_scanout=$false;autoswitch_production=$false}
$failure=$null
try{
    if(-not $VerifyBundle){$null=[IO.Directory]::CreateDirectory($resultDir)}
    Check ((Get-Item -LiteralPath $manifestPath).Length -le 1MB) 'Oversized sealed manifest'
    $m=[IO.File]::ReadAllText($manifestPath) | ConvertFrom-Json
    Validate-Manifest $m;Verify-Assets $m
    if($VerifyBundle){Write-Output 'NW23_BUNDLE_VERIFIED=pass hardware:not_run';return}
    $evidence.source=[ordered]@{head=$m.head;revision=$m.revision;tree=$m.tree;manifest_sha256=(Sha $manifestPath);
        exe_sha256=$m.exe_sha256;collector_sha256=$m.collector_sha256;package=$m.package;score=$m.score;sidecar_sha256=$m.sidecar_sha256}
    $allTicks=[int[]]@(foreach($c in $m.cases){foreach($tick in $c.parity){[int]$tick}})
    $both=@{}
    foreach($mode in @('common','dxr')){
        $visit="parity-$mode";$lines=Invoke-Player $visit @('--nw23-hash',$mode,($allTicks -join ','))
        Record-Device $lines $m $mode $visit
        $both[$mode]=Read-Hashes $lines $m $allTicks $mode
    }
    $good=Compare-Hashes $m $both.common $both.dxr $receipts
    $evidence.qualifying_cues=$good
    $evidence.requested_frame_digests_per_arm=$allTicks.Length
    $points=[int[]]@(foreach($i in $good){foreach($p in $m.cases[$i].points){[int]$p.tick}})
    if($points.Length -gt 0){
        $rounds=@{}
        foreach($visit in @('A1','B1','B2','A2')){
            $mode=if($visit[0] -ceq 'A'){'common'}else{'dxr'}
            $tag="profile-$visit-$mode";$lines=Invoke-Player $tag @('--nw23-profile',$mode,($points -join ','))
            Record-Device $lines $m $mode $tag
            $rounds[$visit]=Stage-Times $lines $m $points $mode $visit
            foreach($key in @($rounds[$visit].Keys|Sort-Object)){$receipts.Add($rounds[$visit][$key])}
        }
        Pair-Stages $rounds $receipts
    }
    Check ($good.Length -eq 15) 'One or more cues failed strict display parity/re-entry; whole-playback comparison withheld'
    foreach($mode in @('common','dxr')){
        $tag="playback-$mode";$lines=Invoke-Player $tag @('--nw23-play',$mode)
        Record-Device $lines $m $mode $tag
        $receipts.Add((Cadence $lines $m $mode))
    }
    $evidence.complete=$true
}catch{
    $msg=$_.Exception.Message
    if($msg.StartsWith('NW23:')){$failure=$msg}else{$failure='NW23: Invalid receipt, unavailable input or local I/O error'}
    if($VerifyBundle){throw}
    $evidence.failure=$failure
}finally{
    try{
        if(-not $VerifyBundle){
            $evidence.runs=$runs.ToArray();$evidence.receipts=$receipts.ToArray()
            [IO.File]::WriteAllText((Join-Path $resultDir 'summary.json'),(ConvertTo-Json -InputObject $evidence -Depth 14),$utf8)
            Check (-not (Test-Path -LiteralPath $zip)) 'Refusing to overwrite an existing result archive'
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [IO.Compression.ZipFile]::CreateFromDirectory($resultDir,$zip,[IO.Compression.CompressionLevel]::Optimal,$false)
            Write-Host "Return only: $zip"
        }
    }finally{if([IO.Directory]::Exists($privateTemp)){[IO.Directory]::Delete($privateTemp,$true)}}
}
if($null -ne $failure){throw $failure}
