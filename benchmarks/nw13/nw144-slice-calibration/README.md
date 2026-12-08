# NW-144 stock DXIL calibration handoff (PR #145)

This directory preserves the exact locally tested stock-calibration evidence; it does not activate Stage 2 or qualify a chart shader. The experiment source is under [`tools/nw13/nw144_slice_spike`](../../../tools/nw13/nw144_slice_spike/README.md). Its upstream README is deliberately retained verbatim, including the historical private-scratch status. This commit is the publication of that experiment, not a change to its results. The owner compiled stock at head `8c23abf7d12f873b665cdf6a4e2ad3f12429bdf1`, tree `1e4c70c7c7ea5467174890ef50000a1a11f65302`, base `c6d9020c04bb3f3d7eb95c4f8557652ae379adda`; publishing the files does not move that evidence to a different source revision.

## Inventory and replay

- `NW144_DXIL_slice_spike.zip`: exact initial revision-1 source bundle used by the original owner run. Not the current comparator.
- `NW144-results.zip`: original owner compilation and first BLOCKED comparison receipt, all three HLSL sources, real DXIL containers, actual `.ll` listings, and bounded logs. Do not execute or substitute the binary payloads as shipping packages.
- `NW144-results-95a871a0cfee.zip`: exact owner replay bundle (44 tests and exit 0), using revision 2 and Windows PowerShell 5.1. No fresh compile, GPU or CI.
- `original-receipt.json`, `owner-replay.json`, `author-replay.json`: original and replay JSON exposed for inspection; the exact archives remain authoritative. The two replay reports have equal parsed JSON.
- `SHA256SUMS.json`: SHA-256, byte length and Git blob identity of the retained source/evidence files. It excludes itself and this explanatory README.

From the repository root, run (Python 3.12 or 3.13):

```sh
python -B tools/nw13/nw144_slice_spike/replay_nw144.py benchmarks/nw13/nw144-slice-calibration/NW144-results.zip --out nw144-local-replay.json
```

Use a new output file. For the controls, from `tools/nw13/nw144_slice_spike`, run `python -B -m unittest -v test_nw144_slice_spike.py`.

On Windows, run from the repository root:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\nw13\nw144_slice_spike\run-nw144-slice-v4.ps1 -ReplayZip (Resolve-Path .\benchmarks\nw13\nw144-slice-calibration\NW144-results.zip).ProviderPath
```

The wrapper writes its new result ZIP and evidence folder next to the invoked script; keep generated output out of source commits. The sibling revision-2 ZIP is the exact tested bundle, not a rebuilt ZIP from the extracted source. For new source changes, use the direct Python driver or deliberately rebuild and re-pin the bundle. Without `-ReplayZip`, the wrapper checks out the **historical** source and obtains authenticated pinned DXC; this is not necessary to repeat the retained comparison. Do not rerun an unchanged failure for diagnosis.

## Evidence boundary and review handoff

The author reran all 44 comparator controls and reproduced the owner's replay report from the retained original archive before this publication. All nine shader files match their original receipt. The original owner compilation is an operator-supplied receipt; replay is not independent authentication of its execution provenance. The positive is a stock-only RGB endpoint mapping (three independent single-use terminal bitcasts); the strict unmapped order still differs and the deliberate clip mutation is rejected. No chart sampling exists in stock v1. The source-owned comparator is not a general equivalence proof, semantic/memory liveness analysis, or real chart-candidate proof. The optional mini shaders were not compiled in the experiment.

Request Astra and Sol independently review the published exact revision-2 comparator, tests, real listings and both receipts, including the restricted opt-in endpoint rule. Review the actual live winner/clip/tap/tone data and control slice against the candidate only after the remaining R2 conditions are established. Do not extrapolate stock calibration to Stage 2. Keep the existing Draft; no new CI route, manual dispatch, chart/wire/renderer activation, merge, or physical GPU claim is authorized by this publication. See [R2](https://github.com/Bateriusz/nodewerk/issues/144#issuecomment-7499159736), [coordinator decision](https://github.com/Bateriusz/nodewerk/pull/145#issuecomment-7514723479), [first checkpoint](https://github.com/Bateriusz/nodewerk/pull/145#issuecomment-7515076735), and [replay checkpoint](https://github.com/Bateriusz/nodewerk/pull/145#issuecomment-7516849152).
