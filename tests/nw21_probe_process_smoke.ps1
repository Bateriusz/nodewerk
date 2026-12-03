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
$names=@('Start-NW21ProbeChild','Complete-NW21ProbeChild','Stop-NW21ProbeChild','Add-BreakTimings','Add-BreakParity')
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
    Write-Output 'NW21_WINPS51_C_BREAK_AGGREGATION=two_ticks,seven_samples,prepare_primary,transition_parity'
    Write-Output 'NW21_WINPS51_CHILD_REGRESSION=fast_zero,fast_nonzero,dual_large_streams,overlap,bounded_timeout'
} finally {
    # Never re-use the fixture directory or any user file.
    Remove-Item -LiteralPath $temp -Recurse -Force
}
