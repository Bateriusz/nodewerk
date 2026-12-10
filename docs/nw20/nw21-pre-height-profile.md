# NW-21: native UHD c_pre_c and c_pre_f measurement

This separate Windows bundle contains an optional diagnostic player whose
baseline embeds the exact ordinary 3840×2160 NWP played from commit `26e3b1e`.
No candidate changes an ordinary export. Native measurement uses the same
render engine and dispatch schedule; it collects fixed-tick GPU timestamps,
rather than measuring display scanout or app pacing.

| Cue | Slow / supplemental tick | Prepare / primary instruction (shader) | Scratch lifetime alias |
| --- | --- | --- | --- |
| `c_pre_c` | 2,400,906 / 2,304,005 | 224 (58) / 228 (57) | [99,533,488, 99,567,288) |
| `c_pre_f` | 4,090,983 / 4,278,867 | 428 (114) / 432 (113) | [99,533,328, 99,567,128) |

Each candidate computes both signed FP32 heights on its 65×65 cell-vertex grid
once in its existing 1×1×1 prepare dispatch. `c_pre_c` keeps its rising-square
gain association and .25 UV scale; `c_pre_f` keeps its falling-square law and
.332499981 scale. Both keep their own map, clock, mask, interpolated basis and
tie rules. The 33,800-byte alias is in the future AO output plane, before the
first full AO overwrite and wholly separate from Refit and primary normals.
No added allocations, barriers or dispatches. The Windows gate compares all
four original blobs against the exact baseline DXIL, compiles the candidate
with precise sinks, verifies pinned FP32 tick/basis/per-texel normalization,
including an explicit `precise` basis for `c_pre_f`. The independent signed
vertex check could initially pass even while software ray FP32 depth differed
at the slow sample. Isolating the explicit basis sink fixed that sample
without changing the nearly flat final frame; making all intermediate
variables precise was not equivalent there. The artifact remains gated
on physical full-frame parity and requires both signed heights to match a direct software D3D12 (WARP)
witness for all 4,225 vertices at both selected ticks of each cue.

Extract the bundle to a fresh directory. On the same RTX setup, use a single
monitor whose desktop fits 3840×2160 (a 4096×2160 desktop is fine). From the
extracted directory in Windows PowerShell 5.1, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Keep the window foreground until the command completes. No sounds or complete
demo play in this test. Allow about two minutes for the fixed-tick samples and
several window/graphics initializations; no PresentMon or frame dumps.

* First record ordinary GPU frame, primary, prepare and remaining dispatch
  intervals. Cache parity/timing only runs when the primary is the largest
  dispatch and accounts for a majority of the enclosing GPU frame at the slow
  tick. If not, the ordinary ranking is retained without inferring a cache win.
* Verify exact native RGBA8 hashes in both arms: preceding cue, first cue
  frame, slow and supplemental tick, last cue frame, following cue and
  re-entry to the same slow tick. No candidate timing after any parity mismatch.
* If the cue passes, use A/B/B/A order (A = ordinary) with two warm-ups and
  seven retained samples per tick and arm. Whole GPU-frame intervals include
  the existing prepare, barriers and post passes; individual-stage timings are
  also included.

Return only the printed `nw21-result-<id>.zip`, even if a cue fails. The
archive contains the exact receipt, raw GPU timestamps, native frame hashes,
and summary; no full-resolution frames. Do not repeat full-film playback for
these candidate tests. The existing normal playback records are the cadence
comparator after a reviewed, measured promotion.
