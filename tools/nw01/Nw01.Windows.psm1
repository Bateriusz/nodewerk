Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-NwRepoRoot {
    [CmdletBinding()]
    param([string]$RepoRoot = "")
    if (-not [string]::IsNullOrWhiteSpace($RepoRoot)) {
        return (Resolve-Path $RepoRoot).Path
    }
    return (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
}

function Get-NwToolchainContract {
    [CmdletBinding()]
    param([string]$RepoRoot = "")

    $root = Get-NwRepoRoot -RepoRoot $RepoRoot
    $manifestPath = Join-Path $root "benchmarks/toolchain-manifest.v1.json"
    if (-not (Test-Path $manifestPath -PathType Leaf)) {
        throw "Toolchain manifest not found: $manifestPath"
    }
    $manifest = Get-Content -Raw $manifestPath | ConvertFrom-Json
    $selected = $manifest.selected_toolchain
    $pins = $manifest.pinned_dependencies
    $clang = $manifest.evaluated_toolchains | Where-Object { $_.toolchain_id -eq "clang-cl-lld" } | Select-Object -First 1
    $msvc = $manifest.evaluated_toolchains | Where-Object { $_.toolchain_id -eq "msvc-ltcg" } | Select-Object -First 1
    if (-not $clang -or -not $msvc) {
        throw "Toolchain manifest does not contain both clang-cl-lld and msvc-ltcg evaluated toolchains."
    }

    $windowsSdkVersion = [string]$pins.windows_sdk_version
    $msvcCompilerVersion = [string]$msvc.compiler_version
    $msvcLinkerVersion = [string]$msvc.linker_version
    # Package directory identity is distinct from the compiler/linker file versions.
    $sources = Get-NwProvisioningSources -RepoRoot $root
    $msvcToolsetVersion = [string]$sources.visual_studio.msvc_toolset_package
    if ($msvcToolsetVersion -notmatch '^14\.[0-9]+\.[0-9]+$' -or
        $msvcCompilerVersion -notmatch '^19\.[0-9]+\.[0-9]+$' -or
        $msvcLinkerVersion -notmatch '^14\.[0-9]+\.[0-9]+\.[0-9]+$' -or
        ($msvcToolsetVersion -split '\.')[1] -ne ($msvcCompilerVersion -split '\.')[1] -or
        ($msvcToolsetVersion -split '\.')[1] -ne ($msvcLinkerVersion -split '\.')[1] -or
        $clang.compiler_version -ne $clang.linker_version) {
        throw "The toolchain manifest and provisioning source package identities disagree."
    }
    $sdkParts = @($windowsSdkVersion -split '\.')
    if ($sdkParts.Count -lt 3 -or $sdkParts[2] -notmatch '^[0-9]+$') {
        throw "Toolchain manifest pins an invalid Windows SDK version: '$windowsSdkVersion'."
    }

    [pscustomobject]@{
        RepoRoot = $root
        CMakeVersion = [string]$pins.cmake_version
        NinjaVersion = [string]$pins.ninja_version
        LlvmVersion = [string]$clang.compiler_version
        DxcVersion = [string]$pins.dxc_version
        MsvcCompilerVersion = $msvcCompilerVersion
        MsvcLinkerVersion = $msvcLinkerVersion
        MsvcToolsetVersion = $msvcToolsetVersion
        MsvcToolsetMajorMinor = (($msvcToolsetVersion -split '\.')[0..1] -join '.')
        WindowsSdkVersion = $windowsSdkVersion
        WindowsSdkBuild = [string]$sdkParts[2]
        SelectedToolchain = [string]$selected.toolchain_id
    }
}

function Get-NwProvisioningSources {
    [CmdletBinding()]
    param([string]$RepoRoot = "")
    $root = Get-NwRepoRoot -RepoRoot $RepoRoot
    $path = Join-Path $root "tools/nw01/toolchain-sources.json"
    if (-not (Test-Path $path -PathType Leaf)) {
        throw "Provisioning source manifest not found: $path"
    }
    return Get-Content -Raw $path | ConvertFrom-Json
}

function Get-NwToolVersionIdentities {
    <#
        Repository-owned mapping from a semantic pinned version to the exact
        binary identity reported by the distributed executable. The pin in the
        toolchain manifest is a contract version; some upstream release archives
        report an additional build component (for example DXC 1.8.2407 reports
        "1.8.2407.12"). This file is the single place where that identity is
        recorded so the verifier does not accept an arbitrary nearby version.
    #>
    [CmdletBinding()]
    param([string]$RepoRoot = "")
    $root = Get-NwRepoRoot -RepoRoot $RepoRoot
    $path = Join-Path $root "tools/nw01/tool-version-identities.json"
    if (-not (Test-Path $path -PathType Leaf)) {
        throw "Tool version identity mapping not found: $path"
    }
    return Get-Content -Raw $path | ConvertFrom-Json
}

function Get-NwReportedToolVersions {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Tool,
        [Parameter(Mandatory)][string]$Expected,
        [string]$RepoRoot = ""
    )
    $mapping = Get-NwToolVersionIdentities -RepoRoot $RepoRoot
    $toolProperty = $mapping.PSObject.Properties[$Tool]
    if ($null -eq $toolProperty -or $null -eq $toolProperty.Value) {
        throw "Tool version identity mapping has no entry for '$Tool'."
    }
    $versionProperty = $toolProperty.Value.PSObject.Properties[$Expected]
    if ($null -eq $versionProperty -or $null -eq $versionProperty.Value) {
        throw "Tool version identity mapping has no exact identity for '$Tool' pinned version '$Expected'."
    }
    $reported = @($versionProperty.Value.reported_versions)
    if ($reported.Count -eq 0 -or @($reported | Where-Object { [string]::IsNullOrWhiteSpace([string]$_) }).Count -gt 0) {
        throw "Tool version identity mapping for '$Tool' pinned version '$Expected' does not list non-empty reported_versions."
    }
    return $reported
}

function ConvertTo-NwToolsetVersion {
    <# Normalize a Visual Studio toolset/compiler version to MAJOR.MINOR.PATCH. #>
    param([string]$Value)
    $trimmed = ([string]$Value).Trim().TrimEnd('\')
    $parts = @($trimmed -split '\.')
    if ($parts.Count -ge 3) { return ($parts[0..2] -join '.') }
    return $trimmed
}

function Expand-NwTemplate {
    param([Parameter(Mandatory)][string]$Template, [Parameter(Mandatory)][string]$Version)
    return $Template.Replace("{version}", $Version)
}

function Get-NwVisualStudioSelection {
    <#
        Resolve the Visual Studio build-tools selector from the authoritative
        toolchain manifest. Component templates in toolchain-sources.json may
        reference {msvc_toolset}, {msvc_toolset_major_minor},
        {windows_sdk_version} and {windows_sdk_build}. Literal component IDs are
        also accepted but are cross-checked against the manifest so a stale
        duplicate pin fails deterministically instead of drifting.
    #>
    [CmdletBinding()]
    param([string]$RepoRoot = "")

    $contract = Get-NwToolchainContract -RepoRoot $RepoRoot
    $sources = Get-NwProvisioningSources -RepoRoot $RepoRoot
    $vs = $sources.visual_studio
    if ($null -eq $vs) { throw "Provisioning sources do not define visual_studio." }

    $toolsetParts = @($contract.MsvcToolsetVersion -split '\.')
    $toolsetMajorMinor = ($toolsetParts[0..1] -join '.')
    $templates = @($vs.components)
    if ($templates.Count -eq 0) {
        throw "Provisioning sources do not define any Visual Studio components."
    }
    $components = @(
        foreach ($template in $templates) {
            $component = [string]$template
            $component = $component.Replace('{msvc_toolset}', $contract.MsvcToolsetVersion)
            $component = $component.Replace('{msvc_toolset_major_minor}', $toolsetMajorMinor)
            $component = $component.Replace('{windows_sdk_version}', $contract.WindowsSdkVersion)
            $component = $component.Replace('{windows_sdk_build}', $contract.WindowsSdkBuild)
            $component
        }
    )

    foreach ($component in $components) {
        if ($component -match '^Microsoft\.VisualStudio\.Component\.VC\.([0-9]+\.[0-9]+)\.') {
            $componentMajorMinor = $matches[1]
            if ($componentMajorMinor -ne $toolsetMajorMinor) {
                throw "Visual Studio component '$component' does not match pinned MSVC toolset $toolsetMajorMinor (selected $componentMajorMinor)."
            }
        }
        if ($component -match 'Windows11SDK\.([0-9]+)') {
            $componentSdkBuild = $matches[1]
            if ($componentSdkBuild -ne $contract.WindowsSdkBuild) {
                throw "Visual Studio component '$component' does not match pinned Windows SDK $($contract.WindowsSdkVersion) (selected build $componentSdkBuild)."
            }
        }
    }
    if (-not ($components | Where-Object { $_ -match 'Windows11SDK\.' })) {
        throw "Visual Studio component list does not include the pinned Windows SDK build $($contract.WindowsSdkBuild)."
    }

    $toolsetComponents = @($components | Where-Object { $_ -match '^Microsoft\.VisualStudio\.Component\.VC\.[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+\.x86\.x64$' })
    if ($toolsetComponents.Count -ne 1) {
        throw "Provisioning sources must identify one exact x64 Visual Studio toolset component."
    }
    return [pscustomobject]@{
        WindowsSdkVersion = $contract.WindowsSdkVersion
        WindowsSdkBuild = $contract.WindowsSdkBuild
        VcVarsVersion = $contract.MsvcToolsetVersion
        VcVarsFallbackVersion = ""
        Components = $components
        ToolsetComponent = $toolsetComponents[0]
    }
}

function Get-NwCommandOutput {
    param(
        [Parameter(Mandatory)][string]$Executable,
        [string[]]$Arguments = @("--version")
    )
    try {
        return (& $Executable @Arguments 2>&1 | Out-String).Trim()
    } catch {
        return ""
    }
}

function Test-NwExactVersion {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][ValidateSet("cmake", "ninja", "clang-cl", "lld-link", "dxc", "cl", "link")][string]$Tool,
        [Parameter(Mandatory)][string]$Executable,
        [Parameter(Mandatory)][string]$Expected,
        [string]$RepoRoot = ""
    )

    if (-not (Test-Path $Executable -PathType Leaf)) { return $false }
    $args = @("--version")
    if ($Tool -in @("cl", "link")) { $args = @() }
    $output = Get-NwCommandOutput -Executable $Executable -Arguments $args
    return (Test-ExactVersionOutput -Tool $Tool -Expected $Expected -Output $output -RepoRoot $RepoRoot)
}

# Internal comparison only: reuse the banner from the exact process just
# observed by this resolver/doctor. This is not an exported admission API.
function Test-ExactVersionOutput {
    param([string]$Tool, [string]$Expected, [string]$Output, [string]$RepoRoot = "")
    if ([string]::IsNullOrWhiteSpace($Output)) { return $false }
    switch ($Tool) {
        "cmake" { return $output -match ("cmake version\s+" + [regex]::Escape($Expected) + "(?:\s|$)") }
        "ninja" { return (($output -split "`r?`n")[0].Trim() -eq $Expected) }
        "clang-cl" { return $output -match ("clang version\s+" + [regex]::Escape($Expected) + "(?:\s|$)") }
        "lld-link" { return $output -match ("LLD\s+" + [regex]::Escape($Expected) + "(?:\s|$)") }
        # DXC release archives report a binary identity that carries an
        # additional build component (the pinned 1.8.2407 release reports
        # identities such as "1.8.2407.7"/"1.8.2407.12"). The repository-owned
        # mapping is authoritative and the match remains exact: a different
        # build suffix or a longer numeric token is still rejected.
        "dxc" {
            foreach ($identity in @(Get-NwReportedToolVersions -Tool "dxc" -Expected $Expected -RepoRoot $RepoRoot)) {
                if ($output -match ("(?<![0-9.])" + [regex]::Escape([string]$identity) + "(?![0-9.])")) {
                    return $true
                }
            }
            return $false
        }
        # MSVC localizes the surrounding banner text (for example Polish cl.exe
        # prints "wersja kompilatora"), so compiler/linker validation must bind
        # to the exact numeric version token rather than English words.
        "cl" { return $output -match ("(?<![0-9.])" + [regex]::Escape($Expected) + "(?![0-9.])") }
        "link" { return $output -match ("(?<![0-9.])" + [regex]::Escape($Expected) + "(?![0-9.])") }
    }
}

function Assert-NwExactToolVersion {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Tool,
        [Parameter(Mandatory)][string]$Executable,
        [Parameter(Mandatory)][string]$Expected,
        [string]$Label = "",
        [string]$RepoRoot = ""
    )
    if (Test-NwExactVersion -Tool $Tool -Executable $Executable -Expected $Expected -RepoRoot $RepoRoot) {
        return
    }
    $detected = Get-NwCommandOutput -Executable $Executable -Arguments $(if ($Tool -in @("cl", "link")) { @() } else { @("--version") })
    if ([string]::IsNullOrWhiteSpace($detected)) { $detected = "<no version banner>" }
    $name = if ([string]::IsNullOrWhiteSpace($Label)) { $Tool } else { $Label }
    throw "$name exact version $Expected was not detected at ${Executable} (detected: $detected)"
}

function Find-NwExactCommand {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Tool,
        [Parameter(Mandatory)][string]$Expected,
        [string[]]$AdditionalCandidates = @()
    )

    $resolved = Resolve-NwToolCandidate -Name $Name -Tool $Tool -Expected $Expected -AdditionalCandidates $AdditionalCandidates
    if ($null -ne $resolved -and $resolved.Exact) { return [string]$resolved.Executable }
    return $null
}

function Resolve-NwToolCandidate {
    <#
        Return the best candidate for a tool as an object with Executable,
        Detected and Exact fields. An exact pinned match always wins; otherwise
        the first executable that produced a version banner is returned with
        Exact=$false so doctor can report expected-versus-detected.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Tool,
        [Parameter(Mandatory)][string]$Expected,
        [string[]]$AdditionalCandidates = @()
    )

    $candidates = New-Object System.Collections.Generic.List[string]
    foreach ($candidate in $AdditionalCandidates) {
        if (-not [string]::IsNullOrWhiteSpace($candidate)) { $candidates.Add($candidate) }
    }
    foreach ($cmd in @(Get-Command $Name -All -ErrorAction SilentlyContinue)) {
        if ($cmd.Source) { $candidates.Add([string]$cmd.Source) }
    }

    $firstAvailable = $null
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (-not (Test-Path $candidate -PathType Leaf)) { continue }
        $args = if ($Tool -in @("cl", "link")) { @() } else { @("--version") }
        $output = Get-NwCommandOutput -Executable $candidate -Arguments $args
        if ([string]::IsNullOrWhiteSpace($output)) { continue }
        $detected = (($output -split "`r?`n")[0]).Trim()
        if (Test-ExactVersionOutput -Tool $Tool -Expected $Expected -Output $output) {
            return [pscustomobject]@{ Executable = $candidate; Detected = $detected; Exact = $true }
        }
        if ($null -eq $firstAvailable) {
            $firstAvailable = [pscustomobject]@{ Executable = $candidate; Detected = $detected; Exact = $false }
        }
    }
    return $firstAvailable
}

function Add-NwPathEntry {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Path,
        [switch]$ExportGitHubPath
    )
    if (-not (Test-Path $Path -PathType Container)) {
        throw "PATH directory does not exist: $Path"
    }

    # vcvars64.bat prepends Windows SDK tool directories, and recent Windows SDK
    # images may carry a newer dxc.exe. Merely detecting that our pinned path is
    # already somewhere in PATH is therefore insufficient: deterministic
    # execution requires the repository-selected standalone directory to be
    # moved to the front every time the build environment is entered.
    $normalized = [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
    $parts = @(
        $env:PATH -split ';' |
            Where-Object {
                if ([string]::IsNullOrWhiteSpace($_)) { return $false }
                try {
                    return [System.IO.Path]::GetFullPath($_).TrimEnd('\') -ne $normalized
                } catch {
                    return $_ -ne $Path
                }
            }
    )
    $env:PATH = (@($Path) + $parts) -join ';'

    if ($ExportGitHubPath) {
        if ([string]::IsNullOrWhiteSpace($env:GITHUB_PATH)) {
            throw "GITHUB_PATH is not available."
        }
        Add-Content -Path $env:GITHUB_PATH -Value $Path
    }
}

function Test-NwTransientDownloadException {
    param([Parameter(Mandatory)]$Exception)
    $messages = New-Object System.Collections.Generic.List[string]
    $current = $Exception
    for ($depth = 0; $depth -lt 5 -and $null -ne $current; $depth++) {
        if (-not [string]::IsNullOrWhiteSpace([string]$current.Message)) {
            $messages.Add([string]$current.Message)
        }
        $current = $current.InnerException
    }
    $message = $messages -join ' | '
    $statusCode = $null
    if ($Exception.PSObject.Properties.Name -contains "Response" -and $Exception.Response) {
        try { $statusCode = [int]$Exception.Response.StatusCode } catch { }
    }
    if ($statusCode -in @(408, 425, 429) -or ($statusCode -ge 500 -and $statusCode -le 599)) {
        return $true
    }
    # HttpRequestException messages from truncated/chunked responses on
    # PowerShell 7 can be as terse as "The response ended prematurely.
    # (ResponseEnded)". They are delivery failures, not HTTP contract
    # rejections, so they must enter the bounded retry/fallback path.
    return $message -match "(?i)(timed? out|timeout|connection.*(closed|reset|refused|abort)|temporar|name resolution|dns|network.*unreachable|response ended prematurely|responseended|premature (end|eof)|unexpected end of (stream|response|file)|error while copying content|copying content to a stream|broken pipe|underlying connection was closed|5\d\d|429)"
}

function Invoke-NwDownloadWithFallback {
    <#
        Download with bounded retries. Only transient delivery failures may use
        the caller-provided fallback probe, and the probe is responsible for
        validating an exact pinned version. Non-transient delivery failures,
        checksum mismatches and malformed/version-invalid archives never reach
        this fallback path because they are raised by the caller after a
        successful download.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Uri,
        [Parameter(Mandatory)][string]$OutFile,
        [Parameter(Mandatory)]$RetryPolicy,
        [scriptblock]$FallbackProbe,
        [scriptblock]$Downloader = { param([string]$TargetUri, [string]$TargetOutFile) Invoke-WebRequest -Uri $TargetUri -OutFile $TargetOutFile -UseBasicParsing }
    )

    $result = Invoke-NwDownload -Uri $Uri -OutFile $OutFile -RetryPolicy $RetryPolicy -Downloader $Downloader
    if ($result.Success) {
        return [pscustomobject]@{
            Downloaded = $true
            FallbackUsed = $false
            FallbackValue = $null
            Attempts = $result.Attempts
            Error = $null
        }
    }
    if (-not $result.TransientFailure) {
        throw "Non-transient download failure for ${Name}: $($result.Error)"
    }

    Write-Warning "[NW-BOOTSTRAP] transient download failure after $($result.Attempts) attempts for $Name; re-checking exact runner-provided installation."
    $fallback = $null
    if ($null -ne $FallbackProbe) { $fallback = & $FallbackProbe }
    if ($null -ne $fallback -and $fallback -ne $false) {
        return [pscustomobject]@{
            Downloaded = $false
            FallbackUsed = $true
            FallbackValue = $fallback
            Attempts = $result.Attempts
            Error = $result.Error
        }
    }
    throw "Transient download failure for $Name and no exact pinned runner-provided fallback is available: $($result.Error)"
}

function Invoke-NwDownload {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Uri,
        [Parameter(Mandatory)][string]$OutFile,
        [Parameter(Mandatory)]$RetryPolicy,
        [scriptblock]$Downloader = { param([string]$TargetUri, [string]$TargetOutFile) Invoke-WebRequest -Uri $TargetUri -OutFile $TargetOutFile -UseBasicParsing }
    )

    $attempts = [int]$RetryPolicy.max_attempts
    $delay = [double]$RetryPolicy.initial_delay_seconds
    $multiplier = [double]$RetryPolicy.backoff_multiplier
    for ($attempt = 1; $attempt -le $attempts; $attempt++) {
        try {
            Write-Host "[NW-BOOTSTRAP] download attempt $attempt/${attempts}: $Uri"
            & $Downloader $Uri $OutFile
            return [pscustomobject]@{ Success = $true; TransientFailure = $false; Attempts = $attempt; Error = $null }
        } catch {
            $transient = Test-NwTransientDownloadException -Exception $_.Exception
            if (-not $transient) { throw }
            if ($attempt -eq $attempts) {
                return [pscustomobject]@{ Success = $false; TransientFailure = $true; Attempts = $attempt; Error = $_.Exception.Message }
            }
            Start-Sleep -Seconds ([int][math]::Ceiling($delay))
            $delay *= $multiplier
        }
    }
    throw "Unreachable download retry state for $Uri"
}

function Assert-NwSha256 {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string]$Expected
    )
    $actual = (Get-FileHash -Algorithm SHA256 -Path $Path).Hash.ToLowerInvariant()
    if ($actual -ne $Expected.ToLowerInvariant()) {
        throw "SHA-256 mismatch for $Path. expected=$Expected actual=$actual"
    }
}

function Assert-NwAuthenticodeSignature {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Path,
        [string]$SubjectContains = ""
    )
    if (-not (Get-Command Get-AuthenticodeSignature -ErrorAction SilentlyContinue)) {
        throw "Get-AuthenticodeSignature is unavailable; refusing to trust $Path without integrity validation."
    }
    $signature = Get-AuthenticodeSignature -FilePath $Path
    if ($null -eq $signature -or $null -eq $signature.SignerCertificate) {
        throw "Authenticode signature validation failed for $Path (not signed)."
    }
    $status = [string]$signature.Status
    $subject = [string]$signature.SignerCertificate.Subject
    if (-not [string]::IsNullOrWhiteSpace($SubjectContains) -and $subject -notlike "*$SubjectContains*") {
        throw "Authenticode signer for $Path ('$subject') does not contain '$SubjectContains'."
    }
    if ($status -ne "Valid") {
        # A certificate subject containing "Microsoft" is not publisher
        # authenticity. Any non-Valid result (including an unknown/indeterminate
        # chain or revocation result) is a hard failure unless the caller
        # supplied an independently verified pinned digest.
        throw "Authenticode signature validation failed for $Path (status=$status, signer='$subject')."
    }
}

function Get-NwVisualStudioInstallPaths {
    param([string]$RepoRoot = "")
    $selection = Get-NwVisualStudioSelection -RepoRoot $RepoRoot
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    if (-not (Test-Path $vswhere -PathType Leaf)) { return @() }

    $query = @(
        "-version", "[17.0,19.0)",
        "-requires", $selection.ToolsetComponent,
        "-property", "installationPath"
    )
    # Reuse an exact registered Build Tools or IDE installation.
    $results = New-Object System.Collections.Generic.List[string]
    foreach ($products in @("Microsoft.VisualStudio.Product.BuildTools", "*")) {
        $paths = & $vswhere -products $products @query
        if ($LASTEXITCODE -ne 0) { continue }
        foreach ($path in @($paths)) {
            $trimmed = ([string]$path).Trim()
            if ([string]::IsNullOrWhiteSpace($trimmed)) { continue }
            $duplicate = $false
            foreach ($existing in $results) {
                if ([string]::Equals($existing, $trimmed, [System.StringComparison]::OrdinalIgnoreCase)) {
                    $duplicate = $true
                    break
                }
            }
            if (-not $duplicate) { $results.Add($trimmed) }
        }
    }
    return $results.ToArray()
}

function Get-NwVisualStudioInstallPath {
    param([string]$RepoRoot = "")
    $paths = @(Get-NwVisualStudioInstallPaths -RepoRoot $RepoRoot)
    if ($paths.Count -eq 0) { return $null }
    return [string]$paths[0]
}

function Assert-NwMsvcSelectedExecutables {
    <#
        Validate the cl.exe/link.exe that PATH actually selects after vcvars.
        Searching every PATH candidate for *some* exact match is not sufficient:
        a wrong 14.40 patch can be active while another installation happens to
        expose the exact binary. Both executables must live under the selected
        VCToolsInstallDir and report the exact pinned versions.
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$MsvcCompilerVersion,
        [Parameter(Mandatory)][string]$MsvcLinkerVersion
    )
    $toolsDirRaw = [string]$env:VCToolsInstallDir
    if ([string]::IsNullOrWhiteSpace($toolsDirRaw)) {
        throw "VCToolsInstallDir is not set; cannot verify the selected MSVC toolchain."
    }
    $toolsDir = [System.IO.Path]::GetFullPath($toolsDirRaw.TrimEnd('\'))
    $ownedBin = Join-Path $toolsDir "bin\Hostx64\x64"
    $failures = New-Object System.Collections.Generic.List[string]
    foreach ($spec in @(
        @{ Name = "cl.exe"; Tool = "cl"; Expected = $MsvcCompilerVersion },
        @{ Name = "link.exe"; Tool = "link"; Expected = $MsvcLinkerVersion }
    )) {
        $cmd = Get-Command ([string]$spec.Name) -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($null -eq $cmd -or [string]::IsNullOrWhiteSpace([string]$cmd.Source)) {
            $failures.Add("$($spec.Name) is not resolvable from the activated PATH")
            continue
        }
        $selectedPath = [System.IO.Path]::GetFullPath([string]$cmd.Source)
        $expectedPath = Join-Path $ownedBin ([string]$spec.Name)
        if (-not [string]::Equals($selectedPath, $expectedPath, [System.StringComparison]::OrdinalIgnoreCase)) {
            $failures.Add("$($spec.Name) '$selectedPath' is not owned by VCToolsInstallDir '$toolsDir' at the required Hostx64/x64 path")
            continue
        }
        if (-not (Test-NwExactVersion -Tool ([string]$spec.Tool) -Executable $selectedPath -Expected ([string]$spec.Expected))) {
            $detected = Get-NwCommandOutput -Executable $selectedPath -Arguments @()
            if ([string]::IsNullOrWhiteSpace($detected)) { $detected = "<no version banner>" }
            $failures.Add("$($spec.Name) '$selectedPath' reports '$detected', expected exact $($spec.Expected)")
        }
    }
    if ($failures.Count -gt 0) {
        throw ("Selected MSVC executables are not the pinned toolchain: " + ($failures -join "; "))
    }
}

function Assert-NwSelectedBuildInputs {
    # Verify the actual first-match x64 compiler/linker search inputs, not
    # merely the version claimed by WindowsSDKVersion.
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$WindowsSdkVersion,
        [Parameter(Mandatory)][string]$VisualStudioInstall
    )

    $vc = [System.IO.Path]::GetFullPath($env:VCToolsInstallDir.TrimEnd('\'))
    $sdk = [System.IO.Path]::GetFullPath($env:WindowsSdkDir.TrimEnd('\'))
    $package = ConvertTo-NwToolsetVersion $env:VCToolsVersion
    $ownedVc = Join-Path $VisualStudioInstall "VC\Tools\MSVC" $package
    if (-not [string]::Equals($vc, [System.IO.Path]::GetFullPath($ownedVc), [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "VCToolsInstallDir '$vc' does not belong to selected Visual Studio instance '$VisualStudioInstall' and package '$package'."
    }
    if ($env:WindowsSDKVersion.TrimEnd('\') -ne $WindowsSdkVersion -or
        $env:UCRTVersion.TrimEnd('\') -ne $WindowsSdkVersion -or
        -not [string]::Equals([System.IO.Path]::GetFullPath($env:UniversalCRTSdkDir.TrimEnd('\')), $sdk, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Selected Windows SDK/UCRT roots and versions do not match the pinned SDK $WindowsSdkVersion."
    }
    $include = Join-Path $sdk "Include" $WindowsSdkVersion
    $lib = Join-Path $sdk "Lib" $WindowsSdkVersion
    foreach ($input in @(
        @{ Variable = "INCLUDE"; Name = "yvals_core.h"; Directory = (Join-Path $vc "include") },
        @{ Variable = "INCLUDE"; Name = "vcruntime.h"; Directory = (Join-Path $vc "include") },
        @{ Variable = "INCLUDE"; Name = "windows.h"; Directory = (Join-Path $include "um") },
        @{ Variable = "INCLUDE"; Name = "d3d12.h"; Directory = (Join-Path $include "um") },
        @{ Variable = "INCLUDE"; Name = "dxgi1_6.h"; Directory = (Join-Path $include "shared") },
        @{ Variable = "INCLUDE"; Name = "sdkddkver.h"; Directory = (Join-Path $include "shared") },
        @{ Variable = "INCLUDE"; Name = "corecrt.h"; Directory = (Join-Path $include "ucrt") },
        @{ Variable = "LIB"; Name = "libcmt.lib"; Directory = (Join-Path $vc "lib\x64") },
        @{ Variable = "LIB"; Name = "libcpmt.lib"; Directory = (Join-Path $vc "lib\x64") },
        @{ Variable = "LIB"; Name = "msvcrtd.lib"; Directory = (Join-Path $vc "lib\x64") },
        @{ Variable = "LIB"; Name = "vcruntime.lib"; Directory = (Join-Path $vc "lib\x64") },
        @{ Variable = "LIB"; Name = "kernel32.lib"; Directory = (Join-Path $lib "um\x64") },
        @{ Variable = "LIB"; Name = "d3d12.lib"; Directory = (Join-Path $lib "um\x64") },
        @{ Variable = "LIB"; Name = "dxgi.lib"; Directory = (Join-Path $lib "um\x64") },
        @{ Variable = "LIB"; Name = "ucrt.lib"; Directory = (Join-Path $lib "ucrt\x64") },
        @{ Variable = "LIB"; Name = "libucrt.lib"; Directory = (Join-Path $lib "ucrt\x64") },
        @{ Variable = "LIB"; Name = "ucrtd.lib"; Directory = (Join-Path $lib "ucrt\x64") }
    )) {
        $expected = Join-Path $input.Directory $input.Name
        if (-not (Test-Path -LiteralPath $expected -PathType Leaf)) {
            throw "Missing pinned build input '$expected'."
        }
        $actual = $null
        foreach ($directory in ([Environment]::GetEnvironmentVariable($input.Variable, "Process") -split ';')) {
            if ([string]::IsNullOrWhiteSpace($directory)) { continue }
            $candidate = Join-Path ($directory.Trim().Trim('"')) $input.Name
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                $actual = [System.IO.Path]::GetFullPath($candidate)
                break
            }
        }
        if (-not [string]::Equals($actual, [System.IO.Path]::GetFullPath($expected), [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "Foreign or missing first-match $($input.Variable) input '$($input.Name)': '$actual'; expected '$expected'."
        }
    }
    $rc = Get-Command rc.exe -ErrorAction Stop | Select-Object -First 1
    $expectedRc = Join-Path $sdk "bin" $WindowsSdkVersion "x64\rc.exe"
    if (-not (Test-Path -LiteralPath $expectedRc -PathType Leaf) -or
        -not [string]::Equals([System.IO.Path]::GetFullPath($rc.Source), [System.IO.Path]::GetFullPath($expectedRc), [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Selected rc.exe '$($rc.Source)' does not match pinned x64 SDK '$expectedRc'."
    }
}

function Import-NwVcVarsEnvironment {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$WindowsSdkVersion,
        [Parameter(Mandatory)][string]$VcVarsVersion,
        [string]$VcVarsFallbackVersion = "",
        [string]$MsvcCompilerVersion = "",
        [string]$MsvcLinkerVersion = "",
        [string]$RepoRoot = "",
        [switch]$ExportGitHubEnv
    )

    $contract = Get-NwToolchainContract -RepoRoot $RepoRoot
    if ([string]::IsNullOrWhiteSpace($MsvcCompilerVersion)) { $MsvcCompilerVersion = $contract.MsvcCompilerVersion }
    if ([string]::IsNullOrWhiteSpace($MsvcLinkerVersion)) { $MsvcLinkerVersion = $contract.MsvcLinkerVersion }

    $installs = @(Get-NwVisualStudioInstallPaths -RepoRoot $RepoRoot)
    if ($installs.Count -eq 0) { throw "Install the exact MSVC x64 component and Windows SDK listed in tools/nw01/toolchain-sources.json using Visual Studio Installer, then rerun NW-01 doctor. No compatible registered Visual Studio 2022/2026 instance was found." }

    $required = @("Path", "INCLUDE", "LIB", "LIBPATH", "VCINSTALLDIR", "VCToolsInstallDir", "VCToolsVersion", "WindowsSdkDir", "WindowsSDKVersion", "WindowsSdkVerBinPath", "UCRTVersion", "UniversalCRTSdkDir")
    $requiredPresence = @("Path", "INCLUDE", "LIB", "LIBPATH", "VCToolsInstallDir", "VCToolsVersion", "WindowsSdkDir", "WindowsSDKVersion", "UCRTVersion", "UniversalCRTSdkDir")
    if ($VcVarsVersion -ne $contract.MsvcToolsetVersion -or $VcVarsFallbackVersion) {
        throw "Only the exact pinned MSVC package $($contract.MsvcToolsetVersion) is supported."
    }
    $versionsToTry = @($VcVarsVersion)
    $failures = New-Object System.Collections.Generic.List[string]
    $selected = $null
    $selectedVcVars = $null
    $selectedEnvironment = $null
    $selectedVcVarsVersion = $null

    # Re-entry is common in multi-export/diagnostic PowerShell callers. Do not
    # run vcvars again on an already verified environment (which can accumulate
    # developer-shell state and fail). Reuse only a registered instance with the
    # complete active environment and the same exact executable/input checks.
    $active = @{}
    foreach ($name in $required) {
        $value = [Environment]::GetEnvironmentVariable($name, "Process")
        if (-not [string]::IsNullOrWhiteSpace($value)) { $active[$name] = $value }
    }
    if ($active.Count -eq $required.Count -and
        ([string]$active["VCToolsVersion"]).TrimEnd('\') -eq $contract.MsvcToolsetVersion -and
        ([string]$active["WindowsSDKVersion"]).TrimEnd('\') -eq $WindowsSdkVersion) {
        foreach ($vsInstall in $installs) {
            $vcvars = Join-Path $vsInstall "VC\Auxiliary\Build\vcvars64.bat"
            if (-not (Test-Path -LiteralPath $vcvars -PathType Leaf)) { continue }
            try {
                $activeVc = [System.IO.Path]::GetFullPath(([string]$active["VCINSTALLDIR"]).TrimEnd('\'))
                $activeSdkBin = [System.IO.Path]::GetFullPath(([string]$active["WindowsSdkVerBinPath"]).TrimEnd('\'))
                if ($activeVc -ne [System.IO.Path]::GetFullPath((Join-Path $vsInstall "VC")) -or
                    $activeSdkBin -ne [System.IO.Path]::GetFullPath((Join-Path $active["WindowsSdkDir"] "bin" $WindowsSdkVersion))) {
                    continue
                }
                Assert-NwMsvcSelectedExecutables -MsvcCompilerVersion $MsvcCompilerVersion -MsvcLinkerVersion $MsvcLinkerVersion
                Assert-NwSelectedBuildInputs -WindowsSdkVersion $WindowsSdkVersion -VisualStudioInstall $vsInstall
            } catch {
                # An incomplete, shadowed or foreign active environment is not
                # an accepted result. Try normal exact activation below.
                continue
            }
            $selected = $vsInstall
            $selectedVcVars = $vcvars
            $selectedEnvironment = $active
            $selectedVcVarsVersion = $VcVarsVersion
            Write-Host "[NW-VCVARS] reusing verified active MSVC/SDK environment"
            break
        }
    }

    # Activate only the exact registered package and verify the actual binaries.
    foreach ($vcvarsVersion in $versionsToTry) {
        if ($null -ne $selected) { break }
        foreach ($vsInstall in $installs) {
            $vcvars = Join-Path $vsInstall "VC\Auxiliary\Build\vcvars64.bat"
            if (-not (Test-Path $vcvars -PathType Leaf)) {
                $failures.Add("${vsInstall}: vcvars64.bat missing")
                continue
            }

            $cmdFile = Join-Path ([System.IO.Path]::GetTempPath()) ("nw01-vcvars-{0}.cmd" -f [guid]::NewGuid().ToString("N"))
            $envDump = @()
            $vcvarsExit = 1
            $vcvarsError = $null
            try {
                @"
@echo off
call "$vcvars" $WindowsSdkVersion -vcvars_ver=$vcvarsVersion
if errorlevel 1 exit /b %errorlevel%
set
"@ | Set-Content -Path $cmdFile -Encoding ascii
                    $envDump = & $env:ComSpec /d /c $cmdFile 2>&1
                    $vcvarsExit = $LASTEXITCODE
                } catch {
                    $vcvarsError = $_.Exception.Message
                    $envDump = @()
                    $vcvarsExit = 1
                } finally {
                    Remove-Item -Force -ErrorAction SilentlyContinue $cmdFile
                }

                $captured = @{}
                foreach ($line in $envDump) {
                    if ($line -match "^([^=]+)=(.*)$") {
                        $name = $matches[1]
                        if ($required -contains $name) { $captured[$name] = $matches[2] }
                    }
                }
                # Publish the last observed values even on a mismatch so doctor
                # can report expected-versus-detected instead of only "missing".
                foreach ($name in $captured.Keys) { Set-Item -Path "Env:$name" -Value $captured[$name] }

                if ($vcvarsExit -ne 0) {
                    $detail = if ([string]::IsNullOrWhiteSpace($vcvarsError)) { "exit $vcvarsExit" } else { $vcvarsError }
                    $failures.Add("${vsInstall} ($vcvarsVersion): vcvars64.bat $detail")
                    continue
                }
                $missing = @($requiredPresence | Where-Object { -not $captured.ContainsKey($_) -or [string]::IsNullOrWhiteSpace([string]$captured[$_]) })
                if ($missing.Count -gt 0) {
                    $failures.Add("${vsInstall} ($vcvarsVersion): missing $($missing -join ',')")
                    continue
                }
                $sdkDetected = ([string]$captured["WindowsSDKVersion"]).TrimEnd('\')
                if (-not [string]::Equals($sdkDetected, $WindowsSdkVersion, [System.StringComparison]::OrdinalIgnoreCase)) {
                    $failures.Add("${vsInstall} ($vcvarsVersion): SDK '$sdkDetected' != '$WindowsSdkVersion'")
                    continue
                }
                $toolsetDetected = ConvertTo-NwToolsetVersion ([string]$captured["VCToolsVersion"])
                if ($toolsetDetected -ne $contract.MsvcToolsetVersion) {
                    $failures.Add("${vsInstall} ($vcvarsVersion): toolset '$toolsetDetected' does not match exact MSVC package $($contract.MsvcToolsetVersion)")
                    continue
                }
                try {
                    Assert-NwMsvcSelectedExecutables -MsvcCompilerVersion $MsvcCompilerVersion -MsvcLinkerVersion $MsvcLinkerVersion
                    Assert-NwSelectedBuildInputs -WindowsSdkVersion $WindowsSdkVersion -VisualStudioInstall $vsInstall
                } catch {
                    $failures.Add("${vsInstall} ($vcvarsVersion): $($_.Exception.Message)")
                    continue
                }
                $selected = $vsInstall
                $selectedVcVars = $vcvars
                $selectedEnvironment = $captured
                $selectedVcVarsVersion = $vcvarsVersion
                break
            }
            if ($null -ne $selected) { break }
        }

    if ($null -eq $selected) {
        throw ("Unable to select exact pinned Visual Studio environment (SDK $WindowsSdkVersion, MSVC package $($contract.MsvcToolsetVersion), cl $MsvcCompilerVersion, link $MsvcLinkerVersion). Install the exact component/SDK and rerun doctor: " + ($failures -join "; "))
    }

    if ($ExportGitHubEnv) {
        if ([string]::IsNullOrWhiteSpace($env:GITHUB_ENV)) { throw "GITHUB_ENV is not available." }
        foreach ($name in $required) {
            if ($selectedEnvironment.ContainsKey($name)) { Add-Content -Path $env:GITHUB_ENV -Value "$name=$($selectedEnvironment[$name])" }
        }
    }
    return [pscustomobject]@{
        VisualStudioInstall = $selected
        VcVars = $selectedVcVars
        VcVarsVersion = $selectedVcVarsVersion
        Environment = $selectedEnvironment
    }
}

function Get-NwStandaloneToolPaths {
    [CmdletBinding()]
    param([string]$RepoRoot = "")
    $contract = Get-NwToolchainContract -RepoRoot $RepoRoot
    $toolsRoot = if ($env:NW_TOOLS_ROOT) { $env:NW_TOOLS_ROOT } else { "C:\Tools" }
    $cmakeRoot = Join-Path $toolsRoot ("CMake-{0}" -f $contract.CMakeVersion)
    $cmakeNested = Join-Path $cmakeRoot ("cmake-{0}-windows-x86_64" -f $contract.CMakeVersion) "bin"
    [pscustomobject]@{
        CMakeBin = $cmakeNested
        NinjaBin = Join-Path $toolsRoot ("Ninja-{0}" -f $contract.NinjaVersion)
        LlvmBin = Join-Path $toolsRoot ("LLVM-{0}" -f $contract.LlvmVersion) "bin"
        DxcBin = Join-Path $toolsRoot ("dxc-{0}" -f $contract.DxcVersion) "bin" "x64"
    }
}

function Get-NwExactLlvmPair {
    [CmdletBinding()]
    param([string]$RepoRoot = "")

    $contract = Get-NwToolchainContract -RepoRoot $RepoRoot
    $paths = Get-NwStandaloneToolPaths -RepoRoot $RepoRoot
    $pins = (Get-NwProvisioningSources -RepoRoot $RepoRoot).llvm
    if ([string]$pins.clang_cl_sha256 -notmatch '^[0-9a-f]{64}$' -or [string]$pins.lld_link_sha256 -notmatch '^[0-9a-f]{64}$') {
        throw "Missing exact LLVM publisher member hashes."
    }
    # Prefer the stock runner installation, then the explicit pinned local root.
    # Never choose clang and lld separately from ambient PATH candidates.
    $directories = @()
    if (-not [string]::IsNullOrWhiteSpace($env:ProgramFiles)) {
        $directories += (Join-Path $env:ProgramFiles "LLVM\bin")
    }
    $directories += $paths.LlvmBin
    foreach ($directory in ($directories | Select-Object -Unique)) {
        $clang = Join-Path $directory "clang-cl.exe"
        $lld = Join-Path $directory "lld-link.exe"
        if (-not (Test-Path -LiteralPath $clang -PathType Leaf) -or -not (Test-Path -LiteralPath $lld -PathType Leaf)) { continue }
        # Check both publisher hashes before executing either candidate.
        if ((Get-FileHash -LiteralPath $clang -Algorithm SHA256).Hash -ne $pins.clang_cl_sha256 -or
            (Get-FileHash -LiteralPath $lld -Algorithm SHA256).Hash -ne $pins.lld_link_sha256) { continue }
        if ((Test-NwExactVersion -Tool "clang-cl" -Executable $clang -Expected $contract.LlvmVersion -RepoRoot $RepoRoot) -and
            (Test-NwExactVersion -Tool "lld-link" -Executable $lld -Expected $contract.LlvmVersion -RepoRoot $RepoRoot)) {
            return [pscustomobject]@{
                ClangExecutable = [System.IO.Path]::GetFullPath($clang)
                LldExecutable = [System.IO.Path]::GetFullPath($lld)
                LlvmBin = [System.IO.Path]::GetFullPath($directory)
            }
        }
    }
    return $null
}

function Get-NwExactStandaloneToolSelection {
    [CmdletBinding()]
    param(
        [string]$RepoRoot = "",
        [bool]$RequireLlvm = $true
    )

    $contract = Get-NwToolchainContract -RepoRoot $RepoRoot
    $paths = Get-NwStandaloneToolPaths -RepoRoot $RepoRoot
    $specs = @(
        @{ Key = "CMake"; Name = "cmake.exe"; Tool = "cmake"; Expected = $contract.CMakeVersion; Canonical = (Join-Path $paths.CMakeBin "cmake.exe") },
        @{ Key = "Ninja"; Name = "ninja.exe"; Tool = "ninja"; Expected = $contract.NinjaVersion; Canonical = (Join-Path $paths.NinjaBin "ninja.exe") },
        @{ Key = "Dxc"; Name = "dxc.exe"; Tool = "dxc"; Expected = $contract.DxcVersion; Canonical = (Join-Path $paths.DxcBin "dxc.exe") }
    )
    $resolved = [ordered]@{}
    foreach ($spec in $specs) {
        $exe = Find-NwExactCommand -Name ([string]$spec.Name) -Tool ([string]$spec.Tool) -Expected ([string]$spec.Expected) -AdditionalCandidates @([string]$spec.Canonical)
        if ([string]::IsNullOrWhiteSpace([string]$exe)) {
            throw "Exact pinned standalone tool '$($spec.Key)' version '$($spec.Expected)' is not available."
        }
        $resolved[$spec.Key] = [System.IO.Path]::GetFullPath([string]$exe)
    }

    $pair = $null
    if ($RequireLlvm) {
        $pair = Get-NwExactLlvmPair -RepoRoot $RepoRoot
        if ($null -eq $pair) {
            throw "Exact pinned LLVM clang-cl/lld-link $($contract.LlvmVersion) pair not found with exact publisher hashes in Program Files or the pinned LLVM installation root. Install the official pinned LLVM x64 release and rerun doctor."
        }
    }

    return [pscustomobject]@{
        CMakeExecutable = $resolved.CMake
        NinjaExecutable = $resolved.Ninja
        ClangExecutable = if ($RequireLlvm) { $pair.ClangExecutable } else { $null }
        LldExecutable = if ($RequireLlvm) { $pair.LldExecutable } else { $null }
        DxcExecutable = $resolved.Dxc
        CMakeBin = (Split-Path -Parent $resolved.CMake)
        NinjaBin = (Split-Path -Parent $resolved.Ninja)
        LlvmBin = if ($RequireLlvm) { $pair.LlvmBin } else { $null }
        DxcBin = (Split-Path -Parent $resolved.Dxc)
    }
}

function Enter-NwBuildEnvironment {
    [CmdletBinding()]
    param(
        [string]$RepoRoot = "",
        [switch]$ExportGitHubEnv,
        [switch]$SkipLlvm
    )
    if (-not $IsWindows) { throw "NW-01 Windows build environment can only be entered on Windows." }
    $contract = Get-NwToolchainContract -RepoRoot $RepoRoot
    $visualStudio = Get-NwVisualStudioSelection -RepoRoot $RepoRoot
    # Import vcvars first because it prepends SDK locations. Then resolve each
    # standalone tool by exact version (canonical C:\Tools copy or exact
    # runner-provided fallback) and deliberately move that selected directory
    # ahead of the SDK. This prevents Windows SDK's newer dxc.exe from
    # shadowing the pinned DXC 1.8.2407 used by NW-01.
    $activated = Import-NwVcVarsEnvironment -WindowsSdkVersion $visualStudio.WindowsSdkVersion -VcVarsVersion $visualStudio.VcVarsVersion -VcVarsFallbackVersion $visualStudio.VcVarsFallbackVersion -MsvcCompilerVersion $contract.MsvcCompilerVersion -MsvcLinkerVersion $contract.MsvcLinkerVersion -RepoRoot $RepoRoot
    $selection = Get-NwExactStandaloneToolSelection -RepoRoot $RepoRoot -RequireLlvm:(-not $SkipLlvm)

    foreach ($entry in @($selection.CMakeBin, $selection.NinjaBin, $selection.LlvmBin, $selection.DxcBin)) {
        if (-not [string]::IsNullOrWhiteSpace([string]$entry)) {
            Add-NwPathEntry -Path $entry
        }
    }

    # Fail immediately if command resolution still disagrees with the exact
    # pinned DXC path after vcvars/path activation.
    $resolvedDxc = (Get-Command dxc.exe -ErrorAction Stop).Source
    if ([System.IO.Path]::GetFullPath($resolvedDxc) -ne [System.IO.Path]::GetFullPath($selection.DxcExecutable)) {
        throw "Pinned DXC precedence failure: command resolution selected '$resolvedDxc', expected '$($selection.DxcExecutable)'"
    }

    # Re-assert the active compiler/linker after standalone PATH entries are
    # prepended. The build environment is only entered when the selected
    # executables are owned by the pinned VCToolsInstallDir and report exact
    # manifest versions.
    Assert-NwMsvcSelectedExecutables -MsvcCompilerVersion $contract.MsvcCompilerVersion -MsvcLinkerVersion $contract.MsvcLinkerVersion
    Assert-NwSelectedBuildInputs -WindowsSdkVersion $contract.WindowsSdkVersion -VisualStudioInstall $activated.VisualStudioInstall
    if (-not $SkipLlvm) {
        foreach ($tool in @(
            @{ Name = "clang-cl.exe"; Expected = $selection.ClangExecutable },
            @{ Name = "lld-link.exe"; Expected = $selection.LldExecutable }
        )) {
            $actual = (Get-Command $tool.Name -ErrorAction Stop).Source
            if (-not [string]::Equals([System.IO.Path]::GetFullPath($actual), $tool.Expected, [System.StringComparison]::OrdinalIgnoreCase)) {
                throw "Pinned LLVM precedence failure: '$actual'; expected '$($tool.Expected)'."
            }
        }
    }

    if ($ExportGitHubEnv) {
        if ([string]::IsNullOrWhiteSpace($env:GITHUB_ENV)) {
            throw "GITHUB_ENV is not available."
        }
        foreach ($name in @("Path", "INCLUDE", "LIB", "LIBPATH", "VCINSTALLDIR", "VCToolsInstallDir", "VCToolsVersion", "WindowsSdkDir", "WindowsSDKVersion", "WindowsSdkVerBinPath", "UCRTVersion", "UniversalCRTSdkDir")) {
            $value = [Environment]::GetEnvironmentVariable($name, "Process")
            if (-not [string]::IsNullOrWhiteSpace($value)) {
                Add-Content -Path $env:GITHUB_ENV -Value "$name=$value"
            }
        }
    }

    return [pscustomobject]@{ Contract = $contract; VisualStudio = $visualStudio; Paths = $selection }
}

function Get-NwDoctorResults {
    [CmdletBinding()]
    param([string]$RepoRoot = "", [switch]$SkipLlvm)
    $contract = Get-NwToolchainContract -RepoRoot $RepoRoot
    $paths = Get-NwStandaloneToolPaths -RepoRoot $RepoRoot
    $specs = @(
        @{ Name = "CMake"; Tool = "cmake"; Expected = $contract.CMakeVersion; Command = "cmake.exe"; Candidate = (Join-Path $paths.CMakeBin "cmake.exe") },
        @{ Name = "Ninja"; Tool = "ninja"; Expected = $contract.NinjaVersion; Command = "ninja.exe"; Candidate = (Join-Path $paths.NinjaBin "ninja.exe") },
        @{ Name = "clang-cl"; Tool = "clang-cl"; Expected = $contract.LlvmVersion; Command = "clang-cl.exe"; Candidate = (Join-Path $paths.LlvmBin "clang-cl.exe") },
        @{ Name = "lld-link"; Tool = "lld-link"; Expected = $contract.LlvmVersion; Command = "lld-link.exe"; Candidate = (Join-Path $paths.LlvmBin "lld-link.exe") },
        @{ Name = "DXC"; Tool = "dxc"; Expected = $contract.DxcVersion; Command = "dxc.exe"; Candidate = (Join-Path $paths.DxcBin "dxc.exe") },
        @{ Name = "MSVC cl"; Tool = "cl"; Expected = $contract.MsvcCompilerVersion; Command = "cl.exe"; Candidate = "" },
        @{ Name = "MSVC link"; Tool = "link"; Expected = $contract.MsvcLinkerVersion; Command = "link.exe"; Candidate = "" }
    )
    $results = foreach ($spec in $specs) {
        if ($SkipLlvm -and $spec.Tool -in @("clang-cl", "lld-link")) { continue }
        # Doctor must inspect the executable the activated environment actually
        # selects. Scanning every PATH candidate could pass because an unrelated
        # installation exposes an exact version while a wrong one is active.
        $command = Get-Command ([string]$spec.Command) -ErrorAction SilentlyContinue | Select-Object -First 1
        $exe = if ($null -ne $command -and -not [string]::IsNullOrWhiteSpace([string]$command.Source)) {
            [string]$command.Source
        } elseif (-not [string]::IsNullOrWhiteSpace([string]$spec.Candidate)) {
            [string]$spec.Candidate
        } else {
            $null
        }
        $ok = $false
        $detected = "not found"
        if (-not [string]::IsNullOrWhiteSpace($exe) -and (Test-Path $exe -PathType Leaf)) {
            $args = if ([string]$spec.Tool -in @("cl", "link")) { @() } else { @("--version") }
            $output = Get-NwCommandOutput -Executable $exe -Arguments $args
            if (-not [string]::IsNullOrWhiteSpace($output)) {
                $detected = (($output -split "`r?`n")[0]).Trim()
            } else {
                $detected = "no version banner"
            }
            $ok = Test-ExactVersionOutput -Tool ([string]$spec.Tool) -Expected ([string]$spec.Expected) -Output $output -RepoRoot $RepoRoot
        }
        [pscustomobject]@{ Name = $spec.Name; Expected = [string]$spec.Expected; Detected = $detected; Pass = $ok; Executable = $exe }
    }
    $sdkOk = $false
    $sdkDetected = if ($env:WindowsSDKVersion) { $env:WindowsSDKVersion.TrimEnd('\') } else { "missing" }
    if ([string]::Equals($sdkDetected, $contract.WindowsSdkVersion, [System.StringComparison]::OrdinalIgnoreCase)) { $sdkOk = $true }
    $results += [pscustomobject]@{ Name = "Windows SDK"; Expected = $contract.WindowsSdkVersion; Detected = $sdkDetected; Pass = $sdkOk; Executable = $env:WindowsSdkDir }
    $toolsetDetected = if ($env:VCToolsVersion) { ConvertTo-NwToolsetVersion $env:VCToolsVersion } else { "missing" }
    $toolsetExpected = $contract.MsvcToolsetVersion
    $toolsetOk = [string]::Equals($toolsetDetected, $toolsetExpected, [System.StringComparison]::OrdinalIgnoreCase)
    $results += [pscustomobject]@{ Name = "MSVC toolset package"; Expected = $toolsetExpected; Detected = $toolsetDetected; Pass = $toolsetOk; Executable = $env:VCToolsInstallDir }
    return $results
}

Export-ModuleMember -Function *-Nw*
