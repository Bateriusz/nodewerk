# NW-21: grouped native 4K shader diagnosis

This is a separate fixed-tick diagnostic, not a playback build or a proposed
optimization. It embeds the exact ordinary UHD package used in the
`f346065` playback handoff (`cc817454…`), including the accepted B score and
both promoted height-cache pairs. Those pairs have nothing to do with these
two scenes: both `c_post` cues use an eight-replica near-first partition and
2,990 plane records. Only the optional renderer uses the split experiment.

| Cue and selected global tick | Prepare / Refit / Primary instruction (shader) |
| --- | --- |
| `c_post_aa`, 6,888,904 | 557 (149) / 559 (150) / 561 (148) |
| `c_post_ab`, 7,273,384 | 632 (170) / 634 (171) / 636 (169) |

First time the exact ordinary dispatches and full GPU frame, twice warming
and retaining seven samples for each cue. If the primary is not the largest
dispatch or accounts for less than half of its frame, the experiment for that
cue stops at the ordinary result. `c_post_aa` additionally traces at
quarter scale during DoF depth; that remains a separate ordinary dispatch.

If the primary dominates, the experiment directly measures two same-frame
dispatches: the real near-first traversal writes the selected hit's exact
world position, depth, normal, object ID and tint into the existing output,
normal and future AO UAV regions. A measured two-resource UAV barrier makes
the packet visible. The real material/lighting/fog phase consumes that
packet, restores the ordinary output and view normals, and leaves the
ordinary AO pass to overwrite its scratch. The split creates no new
working buffer and changes no scene or previous shader source. The shade
pipeline occupies an unused intro slot in this limited probe; its cue is
never entered.

Before using split timings, compare the complete native RGBA8 output at six
ticks per scene: preceding frame, first frame, selected frame, final frame,
following frame, and same-process re-entry. The owner bundle rejects split
inference for a cue on any parity failure. No shader timings are inferred by
subtracting duration of a substituted renderer. The direct trace and shade
numbers include the relevant packet stores/loads and changed dispatch
scheduling; use the explicit barrier interval and the full ordinary/split
frame intervals for context. These do **not** decompose the original fused
dispatch exactly and do not measure displayed FPS.

From a fresh extraction, on the same RTX setup and a desktop that fits
3840×2160 (4096×2160 is fine), run one Windows PowerShell 5.1 command:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Keep the diagnostic window foreground. Return only the printed
`nw21-result-<id>.zip`, including on error. It contains raw timestamps,
native frame hashes and receipts, not full-frame dumps, audio, or a repeat
of the ordinary full-film playback. No new baseline run is requested.
