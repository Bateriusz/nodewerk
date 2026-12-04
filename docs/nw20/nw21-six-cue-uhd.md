# Diagnostics 15: one six-cue native UHD batch

This opt-in Windows player covers the
[six slow cues of the final ordinary run](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7408486728).
The accepted UHD package, FHD/QHD packages, QHD SSAO fix, B score, cue timing,
presentation and normal graphics path are unchanged.

| Cue | Native tick | Existing evidence and planned comparison |
|---|---:|---|
| c_pre_d | 2,808,896 | Historical identical primary 71 dominated at nearby 2,798,143 (33.43–33.61 ms out of 41.39–41.54 ms with near-first). Measure the current slow-window tick and compare the new stack-only primary. |
| c_pre_e | 3,410,332 | Identical primary 92 dominated the older 3,620,240 point (21.19–21.59 ms out of 27.50–27.89 ms); that was a different timeline window. Establish direct attribution here and compare the stack-only primary. |
| c_break | 5,563,132 | The previously qualified cache for 127/128 is already shipping. At 5,513,701 the cached primary measured 11.82–11.91 ms of 20.49–20.65 ms. Targeted cached-path ordinary stage timings at the current selected point only. |
| c_post_aa | 6,888,904 | Ordinary primary 148 measured 49.31/58.71 ms. The split was rejected on display parity. Compare the single-dispatch stack-only alternative, not the split. |
| c_post_ab | 7,273,384 | Ordinary primary 169 measured 51.43/55.65 ms in the grouped profile. The split failed parity, replica rows did not improve RTX time, and the event-0 shortcut removed too little work. Compare the single-dispatch stack-only alternative. |
| c_post_c | 7,988,581 | Three analytic layer stacks and shell, not the partition or cached height field. Ordinary direct stage timings only; Present-return cadence does not attribute cost. |

The four partition candidates keep the exact replica order, near/far tree order,
plane loads, interval updates, mask/coverage checks, stable tie IDs and shading.
The next child that the ordinary loop would pop is carried directly; only a
far sibling waiting on a near subtree needs a stack slot. Each optional arm
replaces that cue's primary shader only. **No** dispatch, UAV barrier, or
scratch buffer is added.

Local DXC 1.8.2407 / llvmpipe controls matched ordinary and candidate FP32
color/depth/normals on the same five 64×64 UHD pixel crops per cue at the first,
selected, and last cue ticks and selected re-entry (61,440 distinct pixels/ticks
per candidate). Instrumented arms were checked against the uninstrumented
outputs before accepting counts. Plane visits were unchanged. The counts of
stack pops, with the same counts of pushes, were:

| Cue | Ordinary | Candidate | Reduction |
|---|---:|---:|---:|
| c_pre_d | 6,797,270 | 663,516 | 90.2% |
| c_pre_e | 5,216,704 | 529,959 | 89.8% |
| c_post_aa | 5,325,063 | 461,045 | 91.3% |
| c_post_ab | 6,471,685 | 697,071 | 89.2% |

These are sampled software work counts, **not** GPU time or occupancy.
Windows tests each candidate's original versus candidate RGB/depth/normals
on the uninstrumented native WARP primary strip. A WARP-rejected shader is
removed from the final archive. The selected cue instead gets a targeted
ordinary profile or the already-valid same-tick ordinary evidence.

Extract this new ZIP to a fresh folder. Keep the player foreground on the
unclipped native 4K desktop (same RTX 5070 Ti / driver 32.0.16.1088). Run once:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Return only the printed `nw21-result-<id>.zip`, even if a case fails. Exact
native display parity at the surrounding cuts, selected frame and re-entry
is mandatory before that candidate's paired A1/B1/B2/A2 timings. Every timed
process retains seven GPU samples after two warmups, including direct primary
and whole-frame spans. A failed parity or timing case does not stop other
cues. There is no playback, AA/AB split re-test, screenshot collection,
scanout measurement, or shipping promotion in this bundle.
