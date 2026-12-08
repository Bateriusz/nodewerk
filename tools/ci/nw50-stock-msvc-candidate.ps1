# NW-50 owner-authorized candidate investigation. No installation, cache or
# production manifest changes. Record the actual binary patch before re-pinning.
[CmdletBinding()]
param()
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or -not $env:RUNNER_TEMP) { throw 'Hosted Windows required' }
Import-Module (Join-Path $PSScriptRoot '../nw01/Nw01.Windows.psm1') -Force
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$contract = Get-NwToolchainContract -RepoRoot $repo
$family = '14.44'
$sdk = $contract.WindowsSdkVersion
$root = Join-Path $env:RUNNER_TEMP ('nw50-stock-' + [guid]::NewGuid().ToString('N'))
$sw = [Diagnostics.Stopwatch]::StartNew()
function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed with exit $LASTEXITCODE" }
}
try {
    New-Item -ItemType Directory -Path $root | Out-Null
    $source = git -C $repo rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $source -cne $env:GITHUB_SHA) { throw 'Unexpected source revision' }
    $tree = git -C $repo rev-parse 'HEAD^{tree}'
    if ($LASTEXITCODE -ne 0 -or $tree -cnotmatch '^[0-9a-f]{40}$') { throw 'Missing tree identity' }
    if (-not $env:ImageOS -or -not $env:ImageVersion) { throw 'Missing runner image identity' }
    Write-Host "NW50 arm=preinstalled-candidate image=$env:ImageOS version=$env:ImageVersion source=$source tree=$tree run=$env:GITHUB_RUN_ID attempt=$env:GITHUB_RUN_ATTEMPT"
    $vswhere = Join-Path $([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Microsoft Visual Studio/Installer/vswhere.exe'
    if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) { throw 'vswhere missing' }
    $raw = & $vswhere -products '*' -version '[17.0,20.0)' -requires Microsoft.VisualStudio.Component.VC.14.44.17.14.x86.x64 -format json -utf8
    if ($LASTEXITCODE -ne 0) { throw 'vswhere failed' }
    $instances = @(($raw -join [Environment]::NewLine) | ConvertFrom-Json | Sort-Object -Property installationVersion -Descending)
    if ($instances.Count -eq 0) { throw 'Preinstalled MSVC 14.44 component unavailable; no installer fallback in this probe' }
    $instance = $instances[0]
    $vcvars = Join-Path $instance.installationPath 'VC/Auxiliary/Build/vcvars64.bat'
    if (-not (Test-Path -LiteralPath $vcvars -PathType Leaf)) { throw 'Missing vcvars64.bat' }
    $cmd = Join-Path $root 'activate.cmd'
    @"
@echo off
call "$vcvars" $sdk -vcvars_ver=$family
if errorlevel 1 exit /b %errorlevel%
set
"@ | Set-Content -LiteralPath $cmd -Encoding ascii
    $dump = & $env:ComSpec /d /c $cmd 2>&1
    if ($LASTEXITCODE -ne 0) { throw 'Preinstalled vcvars activation failed' }
    # Import only build variables, never print the complete environment.
    $allow = @('Path','INCLUDE','LIB','LIBPATH','VCINSTALLDIR','VCToolsInstallDir','VCToolsVersion','WindowsSdkDir','WindowsSDKVersion','WindowsSdkVerBinPath','UCRTVersion','UniversalCRTSdkDir')
    $captured = @{}
    foreach ($line in $dump) {
        if ([string]$line -match '^([^=]+)=(.*)$' -and $allow -contains $matches[1]) {
            $captured[$matches[1]] = $matches[2]
        }
    }
    foreach ($name in $allow) {
        if ($captured.ContainsKey($name)) { [Environment]::SetEnvironmentVariable($name, $captured[$name]) }
    }
    foreach ($name in @('Path','INCLUDE','LIB','LIBPATH','VCToolsInstallDir','VCToolsVersion','WindowsSDKVersion')) {
        if (-not $captured.ContainsKey($name) -or [string]::IsNullOrWhiteSpace($captured[$name])) { throw "Missing activated $name" }
    }
    if ($env:WindowsSDKVersion.TrimEnd('\') -cne $sdk -or $env:VCToolsVersion.TrimEnd('\') -cnotmatch '^14\.44\.[0-9]+$') {
        throw 'Wrong SDK or MSVC package family'
    }
    $tools = (Resolve-Path -LiteralPath $env:VCToolsInstallDir).Path
    $instanceTools = (Resolve-Path -LiteralPath (Join-Path $instance.installationPath 'VC/Tools/MSVC')).Path.TrimEnd('\') + '\'
    if (-not $tools.StartsWith($instanceTools,[StringComparison]::OrdinalIgnoreCase)) { throw 'MSVC not owned by selected preinstalled VS instance' }
    $bin = Join-Path $tools 'bin/Hostx64/x64'
    $cl = (Resolve-Path -LiteralPath (Join-Path $bin 'cl.exe')).Path
    $link = (Resolve-Path -LiteralPath (Join-Path $bin 'link.exe')).Path
    if ((Get-Command cl.exe -CommandType Application | Select-Object -First 1).Source -ne $cl -or
        (Get-Command link.exe -CommandType Application | Select-Object -First 1).Source -ne $link) { throw 'Activated PATH does not select candidate tools' }
    $clBanner = Get-NwCommandOutput -Executable $cl -Arguments @()
    $linkBanner = Get-NwCommandOutput -Executable $link -Arguments @()
    $clMatch = [regex]::Match($clBanner,'(?<![0-9.])19\.44\.[0-9]+(?![0-9.])')
    $linkMatch = [regex]::Match($linkBanner,'(?<![0-9.])14\.44\.[0-9]+\.[0-9]+(?![0-9.])')
    if (-not $clMatch.Success -or -not $linkMatch.Success) { throw 'Cannot identify exact candidate banner versions' }
    $compiler = $clMatch.Value
    $linker = $linkMatch.Value
    Assert-NwMsvcSelectedExecutables -MsvcCompilerVersion $compiler -MsvcLinkerVersion $linker
    # The existing exact-version verifier must reject the old pin and a wrong patch.
    if (Test-NwExactVersion -Tool cl -Executable $cl -Expected $contract.MsvcCompilerVersion) { throw 'Old compiler pin unexpectedly accepted' }
    if (Test-NwExactVersion -Tool link -Executable $link -Expected '14.44.0.0') { throw 'Wrong linker pin accepted' }
    Write-Host "NW50 candidate_vs=$($instance.installationVersion) package=$env:VCToolsVersion compiler=$compiler linker=$linker sdk=$sdk"
    Write-Host "NW50 candidate_cl_sha256=$((Get-FileHash -LiteralPath $cl).Hash) candidate_link_sha256=$((Get-FileHash -LiteralPath $link).Hash)"
    Write-Host ('NW50 candidate_activation_seconds={0:F3}' -f $sw.Elapsed.TotalSeconds)
    $flags = @('/nologo','/c','/std:c++20','/W4','/WX','/O1','/Os','/EHs-c-','/GR-','/GS','/guard:cf','/Zc:inline','/Gw','/Gy','/GF','/Brepro','/MT','/GL','/D_HAS_EXCEPTIONS=0','/DNDEBUG','/DNW_PROFILE_RELEASE=1','/DNW_ENABLE_D3D12_VALIDATION=0','/DNW_CRT_LINKAGE_STATIC=1')
    $src = Join-Path $root 'probe.cpp'
    @'
#include <windows.h>
#include <d3d12.h>
#include <cstdio>
int main() {
    const bool ok = GetCurrentProcessId() != 0 && D3D_FEATURE_LEVEL_12_0 == 0xc000;
    std::printf("%d\n", ok ? 1 : 0);
    return ok ? 0 : 1;
}
'@ | Set-Content -LiteralPath $src -Encoding ascii
    $hashes = @()
    foreach ($arm in @('a','b')) {
        $dir = Join-Path $root $arm
        New-Item -ItemType Directory -Path $dir | Out-Null
        $obj = Join-Path $dir 'probe.obj'
        $exe = Join-Path $dir 'probe.exe'
        Invoke-Checked $cl ($flags + @("/Fo$obj",$src))
        Invoke-Checked $link @('/nologo','/LTCG','/OPT:REF','/OPT:ICF=4','/DYNAMICBASE','/HIGHENTROPYVA','/NXCOMPAT','/CETCOMPAT','/guard:cf','/Brepro','/PDBALTPATH:%_PDB%','/INCREMENTAL:NO',"/OUT:$exe",$obj,'kernel32.lib')
        $out = & $exe
        if ($LASTEXITCODE -ne 0 -or "$out" -ne '1') { throw "Candidate smoke failed in arm $arm" }
        $deps = & $link /dump /dependents $exe | Out-String
        if ($LASTEXITCODE -ne 0 -or $deps -match '(?i)\b(?:vcruntime[0-9_]*|msvcp[0-9_]*|ucrtbased|msvcr[0-9_]*)\.dll\b') {
            throw "Unexpected dynamic MSVC CRT dependency or dependency inspection failure in $arm"
        }
        $hash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
        $hashes += $hash
        Write-Host "NW50 candidate_smoke=$arm bytes=$((Get-Item -LiteralPath $exe).Length) sha256=$hash"
    }
    if ($hashes[0] -cne $hashes[1]) { throw 'Candidate smoke reproducibility mismatch' }
    # Actual project translation unit, not a graphics execution claim.
    $fixture = Join-Path $repo 'fixtures/empty_player/main.cpp'
    $fixtureObj = Join-Path $root 'empty_player.obj'
    Invoke-Checked $cl ($flags + @("/Fo$fixtureObj",$fixture))
    Write-Host "NW50 candidate_fixture_compile_bytes=$((Get-Item -LiteralPath $fixtureObj).Length)"
    Write-Host 'NW50 PASS preinstalled candidate compile/link/run, tiny reproducibility and real fixture translation unit only; not production qualification'
} finally {
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
    Write-Host ('NW50 candidate_total_seconds={0:F3}' -f $sw.Elapsed.TotalSeconds)
}
