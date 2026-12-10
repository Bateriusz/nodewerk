# NW-51 one-host qualification handoff (PR 169)

This procedure is scoped to the owner-approved NUC13 / RTX 5070 Ti campaign.
It is not a general Full qualification, release receipt, or permission to
skip any hardware tier in another task.

## Producer and independent admission

The existing Windows BuildChecks job stages the twelve actually measured
release EXEs (three fixtures for each of two toolchains and two build arms),
the original BuildChecks/bootstrap/ledger/reproducibility/shader evidence,
the matching DXIL, an exact Git object snapshot and an isolated Python
runtime. No executable is rebuilt for the handoff. The producer and actual
Windows PowerShell 5.1 preflight must pass; no physical success is claimed.

Before delivery, the coordinator must independently reconcile the final PR
head, tested merge revision/tree and parents, current successful CI attempt,
artifact ID/name and GitHub-reported SHA-256 digest, rehash the actual
downloaded ZIP, and obtain both required same-head reviews. The coordinator
supplies a separate trusted NW51-receipt.json containing:

- identity: format nw51-qualification-v1, repository Bateriusz/nodewerk,
  pr 169, source, tree, head, base, run and attempt (exact values from CI).
- artifact_id: positive integer; artifact_name: nw51-qualification-<source>.
- sha256: lowercase 64-digit SHA-256 of the downloaded archive.

The receipt is an external trust input, not a signature created by the ZIP.
Do not use a receipt embedded in an untrusted archive. Never run an
unreviewed or unmatched artifact. The RTX40 exception requires renewed
owner disposition on a new head before task-specific acceptance.

## Operator (interactive NUC13 desktop)

Use Windows 11 x64, Windows PowerShell 5.1 as Administrator, Git for Windows
on PATH and the NVIDIA driver (including nvidia-smi and NVAPI). No build
toolchain, SDK or system Python installation is needed. The isolated
runtime is included. Use a genuinely clean OS apart from the authorized
Graphics Tools transition. Do not mask SDK/runtime/debug layer components.

Place the exact CI ZIP and independently supplied receipt in a dedicated
directory. From that directory, authenticate before extracting or executing
the launcher. Run this same block after any requested restart:

```powershell
$receipt = Get-Content -Raw -LiteralPath .\NW51-receipt.json | ConvertFrom-Json
$archives = @(Get-ChildItem -File -Filter 'nw51-qualification-*.zip')
if ($archives.Count -ne 1) { throw 'Expected one qualification archive' }
$archive = $archives[0].FullName
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -cne $receipt.sha256) { throw 'Artifact digest mismatch' }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$launcher = Join-Path (Get-Location).Path 'run-nw51.ps1'
$zip = [IO.Compression.ZipFile]::OpenRead($archive)
try {
    $entry = $zip.GetEntry('run-nw51.ps1')
    if ($null -eq $entry) { throw 'Missing launcher' }
    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $launcher, $true)
} finally { $zip.Dispose() }
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $launcher -ArchivePath $archive -ReceiptPath (Resolve-Path .\NW51-receipt.json).Path
```

The launcher validates all bytes and reconstructs source in a temporary
directory. It checks physical identity and creates a private resumable
campaign. Before offering any Graphics Tools change or launching a fixture,
read the actual developer-runtime absence and NVIDIA/Windows power/cache
settings. Unsupported or incomplete observations stop the campaign without
changing the machine. Confirm installation of Graphics Tools if absent. Stage 1 runs
both measured toolchains with validation, records verified ledgers and an
actual RTX50 benchmark, and preserves original hosted evidence separately.
Confirm removal of Graphics Tools when prompted. If Windows requests a
restart, reboot manually and rerun the same command. No forced reboot or
unrelated setting changes. Stage 2 verifies absence, typed validation
failure, and actual no-validation CleanSystem execution using identical
selected EXEs. Unsupported or incomplete observations fail closed.

Exit 0 means both stages were measured and locally admitted; 2 means
incomplete/declined/restart pending; 1 means failure. Preserve the dedicated
work directory, all failure attempts and the private NW51-results.zip.
Return the ZIP privately to the coordinator for reconciliation. If the first
status probe fails before a campaign is admitted, the launcher prints the
private work directory containing its collector logs and failure diagnostics;
return those privately even if NW51-results.zip was not produced. The local
completion record is not a Full PASS or legacy release certificate. No
automatic upload, source modification or merge is performed.
