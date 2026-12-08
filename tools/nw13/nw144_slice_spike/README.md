# NW-144 / PR #145 — optimized DXIL slice feasibility spike

**Revision 2, private scratch only; not a new PR head, not a shader qualification, and not Stage 2 activation.**

## Authority and scope

- Exact published draft head: `8c23abf7d12f873b665cdf6a4e2ad3f12429bdf1`.
- Recorded PR base: `c6d9020c04bb3f3d7eb95c4f8557652ae379adda`.
- [Coordinator decision](https://github.com/Bateriusz/nodewerk/pull/145#issuecomment-7514723479) authorizes physical RTX as a validation path and a bounded prototype, not Stage 2 implementation or merge.
- [R2 §3](https://github.com/Bateriusz/nodewerk/issues/144#issuecomment-7499159736) requires matching actual optimized data/control paths, resources, calls, FP semantics, live witnesses, mutation controls and independent review. This spike implements a deliberately narrower sufficient **textual structural condition** and will reject or decline anything outside it.

## What the spike does

`nw144_slice_spike.py` consumes textual DXC dump listings. It compares all IR instructions, control flow, call operands, attributes, global declarations, resource/entry metadata and store addresses exactly; only numbered SSA/block alpha-renaming and a single explicit SM 6.0 `bufferStore.i32` four-word payload map are allowed. The revision-2 stock-only opt-in additionally admits the exact observed contiguous triplet of independent float-to-i32 bitcasts, each consumed exclusively by its mapped RGB store lane; it compares their source operands and retains every other module line, including store address and alpha. Default comparison is unchanged apart from support for literal quoted DXC helper names. It retains all three shipping RGB words, optionally permitting one separately identified diagnostic i32 definition in the *syntactic* def-use closure of a shipping payload. It reports the witness path, if any. This is intentionally more restrictive than general program equivalence: metadata numbering, general instruction reordering, new helpers, unmatched blocks, unsupported/multiple store forms, different resource/address bindings, and unexpected output maps are not silently accepted.

`STRUCTURAL_MATCH` is not a native DXIL validator result or a semantic proof. `MISMATCH` is failure of the strict structural condition, not proof of different pixels. `INCONCLUSIVE` means the admitted shape or witness could not be established. The tool does not prove memory/alias dataflow, semantic liveness, numerical bounds, output/dispatch correspondence, package inventory, prepared state, schedule, root signatures, or physical GPU behavior. Comparing text supplied via `check` does not independently authenticate its origin. The `stock` driver adds exact checkout, compiler identity and real DXIL container checks but is still **only stock calibration**. The chart is not wired into stock v1. The existing diagnostic `film_pixel_probe.instrument` drops the shipping compositor/tonemap; its output must not be used as evidence of matched shipping color.

The `mini/` HLSL files are optional standalone calibration inputs, not stock Nodewerk source or a chart contract. Their only observer delta is replacing the alpha word with the loaded scalar lane, preserving RGB; `negative_tap.hlsl` deliberately changes the actual byte-address word load. They have not been compiled here. They are not a substitute for the stock or future actual candidate proof.

## Reproduce the local comparator controls

```sh
python -B -m unittest -v test_nw144_slice_spike.py
```

All 44 unit test cases use synthetic IR-shaped text, not compiled DXIL. Revision 2 adds seven tests for quoted helper names, the opt-in RGB bitcast mapping, wrong operands/map, extra consumers, FP/control/resource/address mutations and disallowed reordering. The tests exercise exact and renamed matches, endpoint mapping, a live def-use path, clip, branches, winner/call, PHI, hit coordinate, tap index/byte, tone, FP flags/constants, resource/address changes, quoted content, unsupported cases, and literal Git LF-versus-CRLF refusal. The deterministic stress test checks 100 distinct local-ID permutations and a changed winner under each permutation.

## Run the real stock calibration in a suitable developer environment

Use a clean detached checkout at the exact head above, with literal Git bytes (`core.autocrlf=false`; no implicit conversion), normal repository Python prerequisites, and the repository's authenticated DXC 1.8.2407 installation (including its verified companion libraries). This uses the tracked, ordinary FHD AA1 `fixtures/release-samples/joint-material-layers/stock.nwgraph`, blob `262107d6eca521bb5135b557e283c9f73d82f55b`. It is not the prospective R2 neutral candidate; it calibrates the actual stock emitter only. The driver invokes the repository `nw03_compiler.lower_to_fused_hlsl`, using identical `-T cs_6_0 -E CSMain -HV 2021 -O2 -Qstrip_reflect -Qstrip_debug`, stable relative filenames, the real repository DXIL container validator, and `dxc -dumpbin`. It requires three local compiles: shipping, observer endpoint swizzle, and a clip-mutated observer. It refuses to pass when the negative does not produce a distinct DXIL and strict mismatch, or when the positive is inconclusive. The output must be outside the checkout; no CI is launched.

PowerShell example from this scratch bundle (set the two paths and the independently trusted executable SHA-256; do not treat a hash computed from an unverified download as trust):

```powershell
$Repo = '<clean detached nodewerk checkout>'
$Dxc = '<verified pinned dxc.exe>'
$DxcHash = '<independently authenticated executable SHA-256>'
$Graph = 'fixtures/release-samples/joint-material-layers/stock.nwgraph'
$GraphHash = (Get-FileHash (Join-Path $Repo $Graph) -Algorithm SHA256).Hash.ToLower()
python -B nw144_slice_spike.py stock --repo $Repo --graph $Graph --graph-sha256 $GraphHash --dxc $Dxc --dxc-sha256 $DxcHash --out (Join-Path $env:TEMP 'nw144-stock-calibration')
```

The driver independently checks the graph bytes against the exact Git blob and hashes the selected compiler/emitter/template/manifest files before and after the experiment. It does not claim full package closure or library authentication. The local receipt records actual hashes and result per arm, and preserves bounded private first-failure output on compiler/disassembly failure. Do not retry an unchanged failure. Review the exact receipt and actual listings, sanitize local paths or other private information before publishing, and request independent Astra/Sol review only of the evidence actually available.

For externally authenticated optimized listings, the comparator can be exercised separately:

```sh
python -B nw144_slice_spike.py inspect shipping.ll
python -B nw144_slice_spike.py check shipping.ll observer.ll --map 2,1,0,3
```

For a live diagnostic word with preserved shipping RGB, use `inspect` to identify the exact canonical definition (not just a variable name or guessed role) and verify its source/semantic origin independently; then run `check ... --map 0,1,2,live --witness-definition '<exact canonical definition>'`. The same witness/map must reject the deliberate mutation. A missing path or diagnostic-only value is inconclusive. The optional mini fixture can be compiled with the same pinned flags in three fresh directories with the same relative `shader.hlsl` filename; no GPU execution is necessary for this calibration. It does not replace the real stock run.

## Observed in the current author environment

- GitHub connector read the exact PR head/base, R2, physical feasibility receipt and latest coordinator decision. It read actual `nw03_compiler.py`, `nw13_film.py`, `film.hlsl`, the existing observer, and `offline_shader_pack.py` on that head, including the stock source anchors and compiler flags.
- Local GitHub checkout was blocked by DNS (`Could not resolve host: github.com`). No DXC or libdxcompiler was present in the inspected local environment. The official release-download route was unavailable. No unpinned compiler substitution, fake DXIL, CI dispatch or retry was used.
- **The owner's Windows run has now compiled all three stock arms** on pinned DXC 1.8.2407.7 and the stated exact source. The original comparison was blocked at `unsupported function header`; preserve its receipt. Revision 2 accepts escaped quoted helper names verbatim. Actual stock observer lowering reorders exactly three terminal single-use bitcasts, so the strict comparison still reports a mismatch. The separate explicit endpoint-mapping calibration passes on the retained listings; the changed clip arm is rejected. All nine HLSL/DXIL/listing files match the original recorded hashes. No new compilation, mini compile, chart or physical result was performed in the revision-2 author environment. The original owner-supplied receipt and listing provenance is not independently authenticated by replay.

Replay retained evidence without a checkout, download, DXC or GPU:

```powershell
python -B replay_nw144.py .\NW144-results.zip --out .\NW144-stock-replay-v2.json
```

The replay validates the nine artifact hashes against the original receipt, records both the strict and explicit endpoint comparisons and preserves the original BLOCKED result. It never rewrites the original archive. `run-nw144-slice-v4.ps1` accepts `-ReplayZip` for this path or runs a fresh local stock calibration by default. Its ZIP and evidence folder are created next to the invoked script, with unique names. Temporary compiler/checkout files may remain in TEMP. The PowerShell wrapper has not been executed on Windows in the author environment.

Next: independently review the explicit endpoint rule and real retained listings. If accepted, prototype the actual live witness path on the neutral chart candidate under the R2 admission and evidence boundaries. Stock RGB permutation alone does not establish winner/clip/tap/tone witness equivalence, especially through shared memory. Stage 2 remains blocked pending the remaining evidence and coordinator decision. Keep #145 Draft; no CI workflow changes, package/renderer/chart integration, Ready, or merge.
