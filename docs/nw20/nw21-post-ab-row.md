# NW-21 Diagnostics 13: single-dispatch AB replica rows

This opt-in candidate follows the [reviewer assignment](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7405900128).
It replaces only fused shader 169 on the separate diagnostic player. Ordinary
shipping packages, AA, all other cues, audio and graphics passes are unchanged.
The selected native pixel checkpoint is 7,273,384 ticks in `c_post_ab`.

The eight half-unit replicas are visited Y first, then X, then Z, with each
axis independently reversed with the reflected local ray. Each contiguous
pair of Y replicas shares exactly the same binary32 X/Z slab inputs. Compute
and reuse those two leaf axes once per pair. A row is skipped only when its
closed X/Z interval clipped to the original ray is empty, or its lower bound
is strictly beyond the current **covered** hit. Ambiguous numeric cases
still visit the row. Original leaf IDs, X/Y/Z priority at a tied face, cut
traversal, coverage tests and shading remain in the same order. This is not
a separately rounded envelope around a cluster.

Local DXC/llvmpipe runs matched the uninstrumented RGB/depth and normal
bytes on five 64×64 native-pixel crops at the first, selected, and last
AB ticks, plus selected-frame re-entry. A separate counter variant was
accepted only when it reproduced all seven uninstrumented output words
at each pixel. Across 61,440 distinct pixel/tick samples, it counted
1,474,560 ordinary vs. 704,580 candidate slab-axis evaluations (52.22%
fewer). These are axis checks, including parallel-axis handling, not
measured GPU time or a claim about all UHD pixels.

The hosted WARP control checks raw color, depth and normal on a native UHD
strip before releasing the bundle. This is software evidence, not RTX
parity or performance. On hardware, the two arms first have to match all
six native visible frame hashes at the cuts, selected frame and re-entry.
Only exact parity permits warm paired A1/B1/B2/A2 timings of shader 169 and
whole-frame GPU intervals, all at that same selected tick. These intervals
do not measure scanout or full-playback FPS.

Extract this new ZIP to a fresh folder. Use the same RTX 5070 Ti and driver
as the prior check and keep its window foreground on an unclipped 4K desktop.
Run this once:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Return only the printed `nw21-result-<id>.zip`, even on error. No new AA test,
split traversal, screenshots or full playback.
