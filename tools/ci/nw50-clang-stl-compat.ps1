# NW-50 bounded diagnostic; compare LLVM18 and stock LLVM20 with the same
# exact MSVC 14.44 STL/SDK. No vendor cache publication, no VS installation.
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
    Write-Host "NW50 arm=clang-stl-compatibility image=$env:ImageOS version=$env:ImageVersion source=$source tree=$tree run=$env:GITHUB_RUN_ID attempt=$env:GITHUB_RUN_ATTEMPT"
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
    if ($compiler -cne '19.44.35230' -or $linker -cne '14.44.35230.0' -or $env:VCToolsVersion.TrimEnd('\') -cne '14.44.35207' -or $sdk -cne '10.0.26100.0') { throw 'Candidate MSVC/SDK identity drifted; do not test a different contract' }
    Assert-NwMsvcSelectedExecutables -MsvcCompilerVersion $compiler -MsvcLinkerVersion $linker
    # The existing exact-version verifier must reject the old pin and a wrong patch.
    if (Test-NwExactVersion -Tool cl -Executable $cl -Expected $contract.MsvcCompilerVersion) { throw 'Old compiler pin unexpectedly accepted' }
    if (Test-NwExactVersion -Tool link -Executable $link -Expected '14.44.0.0') { throw 'Wrong linker pin accepted' }
    Write-Host "NW50 candidate_vs=$($instance.installationVersion) package=$env:VCToolsVersion compiler=$compiler linker=$linker sdk=$sdk"
    Write-Host "NW50 candidate_cl_sha256=$((Get-FileHash -LiteralPath $cl).Hash) candidate_link_sha256=$((Get-FileHash -LiteralPath $link).Hash)"
    Write-Host ('NW50 candidate_activation_seconds={0:F3}' -f $sw.Elapsed.TotalSeconds)
    $PSNativeCommandUseErrorActionPreference = $false
    $vcInclude = (Resolve-Path -LiteralPath (Join-Path $tools 'include')).Path
    $vcLib = (Resolve-Path -LiteralPath (Join-Path $tools 'lib/x64')).Path
    $sdkInclude = (Resolve-Path -LiteralPath (Join-Path $env:WindowsSdkDir "Include/$sdk")).Path
    $sdkLib = (Resolve-Path -LiteralPath (Join-Path $env:WindowsSdkDir "Lib/$sdk")).Path
    $sdkIncludes = @('ucrt','shared','um','winrt','cppwinrt') | ForEach-Object { Join-Path $sdkInclude $_ }
    $sdkLibs = @('ucrt/x64','um/x64') | ForEach-Object { Join-Path $sdkLib $_ }
    $env:INCLUDE = (@($vcInclude) + @($sdkIncludes)) -join ';'
    $env:LIB = (@($vcLib) + @($sdkLibs)) -join ';'
    $env:CL = ''
    $env:_CL_ = ''
    $env:LINK = ''
    $env:_LINK_ = ''
    $stl = (Resolve-Path -LiteralPath (Join-Path $vcInclude 'yvals_core.h')).Path
    $windowsHeader = (Resolve-Path -LiteralPath (Join-Path $sdkInclude 'um/Windows.h')).Path
    $libcmt = (Resolve-Path -LiteralPath (Join-Path $vcLib 'libcmt.lib')).Path
    $libcpmt = (Resolve-Path -LiteralPath (Join-Path $vcLib 'libcpmt.lib')).Path
    $kernel32 = (Resolve-Path -LiteralPath (Join-Path $sdkLib 'um/x64/kernel32.lib')).Path
    foreach ($path in @($stl,$windowsHeader,$libcmt,$libcpmt,$kernel32)) {
        Write-Host "NW50 input=$path sha256=$((Get-FileHash -LiteralPath $path).Hash)"
    }
    function Assert-IncludeTrace([string]$Output, [string]$Header) {
        $normalized = $Output.Replace('/','\')
        if (-not $normalized.Contains($Header,[StringComparison]::OrdinalIgnoreCase)) {
            throw "Include trace does not bind selected header $Header"
        }
    }
    function Invoke-CompileTrace([string]$Compiler, [string[]]$Arguments) {
        $lines = @(& $Compiler @Arguments 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
        $joined = $lines -join [Environment]::NewLine
        foreach ($line in $lines) {
            if ($line -match '(?i)yvals_core\.h|windows\.h|STL1000|error:|warning:|fatal error') {
                Write-Host $line
            }
        }
        return [pscustomobject]@{ Code = $code; Output = $joined }
    }
    $src = Join-Path $root 'clang_stl.cpp'
    @'
#include <yvals_core.h>
#include <windows.h>
#include <d3d12.h>
#include <vector>
#include <numeric>
#include <cstdio>
int main() {
    const std::vector<int> values{1, 2, 3};
    const bool ok = std::accumulate(values.begin(), values.end(), 0) == 6 &&
        GetCurrentProcessId() != 0 && D3D_FEATURE_LEVEL_12_0 == 0xc000;
    std::printf("%d\n", ok ? 1 : 0);
    return ok ? 0 : 1;
}
'@ | Set-Content -LiteralPath $src -Encoding ascii
    # Prefer the exact upstream LLVM installation advertised by the image,
    # not whatever clang or link happens to be first on PATH.
    $stockBin = Join-Path $env:ProgramFiles 'LLVM/bin'
    $newClang = (Resolve-Path -LiteralPath (Join-Path $stockBin 'clang-cl.exe')).Path
    $newLld = (Resolve-Path -LiteralPath (Join-Path $stockBin 'lld-link.exe')).Path
    $newVersion = '20.1.8'
    Write-Host "NW50 stock_clang_banner=$(Get-NwCommandOutput -Executable $newClang -Arguments @('--version'))"
    Write-Host "NW50 stock_lld_banner=$(Get-NwCommandOutput -Executable $newLld -Arguments @('--version'))"
    Assert-NwExactToolVersion -Tool clang-cl -Executable $newClang -Expected $newVersion -RepoRoot $repo
    Assert-NwExactToolVersion -Tool lld-link -Executable $newLld -Expected $newVersion -RepoRoot $repo
    if (Test-NwExactVersion -Tool clang-cl -Executable $newClang -Expected $contract.LlvmVersion -RepoRoot $repo) { throw 'New Clang accepted the old pin' }
    foreach ($path in @($newClang,$newLld)) {
        Write-Host "NW50 stock_llvm_input=$path sha256=$((Get-FileHash -LiteralPath $path).Hash)"
    }
    $stockTimer = [Diagnostics.Stopwatch]::StartNew()
    $flags = @('/nologo','/c','/std:c++20','/W4','/WX','/O1','/Os','/EHs-c-','/GR-','/GS','/guard:cf','/Zc:inline','/Gw','/Gy','/GF','/Brepro','/MT','-flto=thin','-Wno-c++98-compat','-Wno-c++98-compat-pedantic',"/clang:-ffile-prefix-map=$repo=.",'/D_HAS_EXCEPTIONS=0','/DNDEBUG','/DNW_PROFILE_RELEASE=1','/DNW_ENABLE_D3D12_VALIDATION=0','/DNW_CRT_LINKAGE_STATIC=1')
    $hashes = @()
    foreach ($arm in @('a','b')) {
        $dir = Join-Path $root $arm
        New-Item -ItemType Directory -Path $dir | Out-Null
        $obj = Join-Path $dir 'probe.obj'
        $exe = Join-Path $dir 'probe.exe'
        $compilation = Invoke-CompileTrace $newClang ($flags + @('/showIncludes',"/Fo$obj",$src))
        if ($compilation.Code -ne 0) { throw "Clang20 candidate compile failed ($arm)" }
        Assert-IncludeTrace $compilation.Output $stl
        Assert-IncludeTrace $compilation.Output $windowsHeader
        # Absolute selected libraries and a closed LIB search path bind CRT/SDK
        # ownership. The linker itself must be the same exact LLVM distribution.
        Invoke-Checked $newLld @('/nologo','/OPT:REF','/OPT:ICF=4','/DYNAMICBASE','/HIGHENTROPYVA','/NXCOMPAT','/CETCOMPAT','/guard:cf','/Brepro','/PDBALTPATH:%_PDB%','/INCREMENTAL:NO',"/OUT:$exe",$obj,$libcmt,$libcpmt,$kernel32)
        $out = & $exe
        if ($LASTEXITCODE -ne 0 -or "$out" -ne '1') { throw "Clang20 smoke execution failed ($arm)" }
        $deps = & $link /dump /dependents $exe | Out-String
        if ($LASTEXITCODE -ne 0 -or $deps -match '(?i)\b(?:vcruntime[0-9_]*|msvcp[0-9_]*|ucrtbased|msvcr[0-9_]*)\.dll\b') {
            throw 'Unexpected dynamic MSVC CRT dependency or dependency inspection failure'
        }
        $hash = (Get-FileHash -LiteralPath $exe).Hash
        $hashes += $hash
        Write-Host "NW50 clang20_release=$arm bytes=$((Get-Item -LiteralPath $exe).Length) sha256=$hash"
    }
    if ($hashes[0] -cne $hashes[1]) { throw 'Clang20 tiny release reproducibility mismatch' }
    $fixture = Join-Path $repo 'fixtures/empty_player/main.cpp'
    $fixtureObj = Join-Path $root 'empty_player.obj'
    Invoke-Checked $newClang ($flags + @("/Fo$fixtureObj",$fixture))
    # Exercise a real STL-bearing project translation unit as well.
    $graph = Join-Path $repo 'src/graph/nw_graph.cpp'
    $graphObj = Join-Path $root 'graph.obj'
    Invoke-Checked $newClang @('/nologo','/c','/std:c++20','/O1','/MT',"/Fo$graphObj",$graph)
    Write-Host ("NW50 stock_llvm20_probe_seconds={0:F3}" -f $stockTimer.Elapsed.TotalSeconds)
    Write-Host 'NW50 clang20_stock=PASS (release smoke, dependency check, reproducibility, real TUs; no full product claim)'
    # Only for the old-Clang control, restore the existing verified official
    # LLVM18 installer or download its repository-pinned upstream asset.
    $oldTimer = [Diagnostics.Stopwatch]::StartNew()
    $sources = Get-NwProvisioningSources -RepoRoot $repo
    if ($contract.LlvmVersion -cne '18.1.8') { throw 'Old LLVM contract drifted' }
    $installer = Join-Path $env:RUNNER_TEMP 'nw01-download-cache/LLVM-18.1.8-win64.exe'
    if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
        $installer = Join-Path $root 'LLVM-18.1.8-win64.exe'
        $url = Expand-NwTemplate -Template ([string]$sources.llvm.url_template) -Version $contract.LlvmVersion
        Invoke-WebRequest -Uri $url -OutFile $installer
        Write-Host 'NW50 old_llvm_payload=downloaded-pinned-artifact'
    } else {
        Write-Host 'NW50 old_llvm_payload=existing-cache'
    }
    Assert-NwSha256 -Path $installer -Expected ([string]$sources.llvm.sha256)
    $oldRoot = Join-Path $root 'llvm18'
    $process = Start-Process -Wait -PassThru -FilePath $installer -ArgumentList '/S',"/D=$oldRoot"
    if ($process.ExitCode -ne 0) { throw "Old LLVM setup failed: $($process.ExitCode)" }
    $oldClang = (Resolve-Path -LiteralPath (Join-Path $oldRoot 'bin/clang-cl.exe')).Path
    $oldLld = (Resolve-Path -LiteralPath (Join-Path $oldRoot 'bin/lld-link.exe')).Path
    Assert-NwExactToolVersion -Tool clang-cl -Executable $oldClang -Expected '18.1.8' -RepoRoot $repo
    Assert-NwExactToolVersion -Tool lld-link -Executable $oldLld -Expected '18.1.8' -RepoRoot $repo
    Write-Host ("NW50 llvm18_control_setup_seconds={0:F3}" -f $oldTimer.Elapsed.TotalSeconds)
    # Use a minimal compile to discriminate STL rejection from release-flag
    # diagnostics; keep the exact same source, include and library authority.
    $oldObj = Join-Path $root 'clang18.obj'
    $old = Invoke-CompileTrace $oldClang @('/nologo','/c','/std:c++20','/MT','/showIncludes',"/Fo$oldObj",$src)
    Assert-IncludeTrace $old.Output $stl
    if ($old.Code -eq 0) { throw 'Clang18 unexpectedly compiled with 14.44 STL; investigate rather than claim rejection' }
    if ($old.Output -notmatch 'STL1000') { throw 'Clang18 failed but did not demonstrate the expected STL1000 incompatibility' }
    Write-Host 'NW50 clang18_with_msvc1444=EXPECTED_STL1000_REJECTION'
    Write-Host 'NW50 PASS bounded compiler/STL compatibility contrast only; no production or full setup qualification'
} finally {
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
    Write-Host ('NW50 candidate_total_seconds={0:F3}' -f $sw.Elapsed.TotalSeconds)
}
# Reaching this point requires all positive checks, the explicit STL1000
# rejection, and cleanup to have succeeded. Do not propagate the intentional
# negative control's native exit status to the GitHub Actions pwsh wrapper.
exit 0
