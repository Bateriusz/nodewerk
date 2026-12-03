# NW-21: focused native UHD `c_break` height-cache A/B

Unzip the separate `the-cube-nw21-diagnostics-<PR head SHA>` artifact to a
fresh directory. Use an attached screen with a desktop of at least
3840×2160, and leave the probe in the foreground. 4096×2160 works
without scaling. In Windows PowerShell, from the extracted directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Return **only `nw21-result-<id>.zip`**, including on failure. Allow about
a minute or two including repeated graphics initialization. There is no
audio, full demo, QHD recap, PresentMon recording or driver change. The
archive includes the exact receipt, full-frame hashes, raw timestamps
and warm per-dispatch medians.

## Previous narrow measurement

At PR commit `4a07f5f`, the RTX 5070 Ti at native 3840×2160 supplied
these medians of seven warmed GPU frames, without the prototype:

| Global tick | FilmPrepare + all GPU work | Primary (shader 127) | Primary share |
|---:|---:|---:|---:|
| 4,917,546 | 76.36976 ms | 66.249984 ms | 86.75% |
| 5,513,701 | 44.81088 ms | 36.7576 ms | 82.03% |

Nearby prior app Present-return medians were about 83.3 and 50.0 ms.
Those are not GPU timestamps or scanout, but the GPU primary is the
dominant measured contributor and accounts for most of each slow window.

## Opt-in cache and controls

The package remains the ordinary UHD export. Only the diagnostic cache
arm replaces `FilmPrepare` (instruction 482, shader 128) and `CSMain`
(instruction 486, shader 127). The new specialization shares one 65×65
grid across all three stacks and both triangle branches; it prepares
**both signed FP32 values** for each grid point using the original
`heightGain(tick)`, signed multiplication, basis, UV drift and bilinear
sampler. Cell walks, triangle math, interval bounds, coverage, tint,
grazing, and stable hit tie order are literally unchanged.

The 33,800 bytes occupy `[99,533,488,99,567,288)` of the existing scratch
resource, in the future AO output plane, not in prepared geometry or
normals. The cache writes all entries anew on each action tick. The exact
bound read/write interval is FilmPrepare → existing UAV barrier → Refit
(disjoint range) → existing UAV barrier → CSMain → existing UAV barrier →
AO (full overwrite) → AOFilter. Those contracts and the cue bind and
dispatch shape are checked before compiling deltas. There is no package
allocation, schema change, new dispatch or new barrier. The original
Windows shaders, production QHD filter, schedule and audio stay in place.

## Comparison

1. Baseline and candidate each execute the cut into and out of `c_break`,
   both slow ticks, and re-entry to the first slow tick in one live
   process. All seven final native RGBA8 hashes must match across arms
   and the repeat must match its original. No timing is collected on a
   parity failure.
2. Run baseline → cache → cache → baseline, in fresh processes. At each
   physical tick, two frames are warm-ups and seven are measured.
   Compare **both** primary GPU time and enclosing GPU frame time.
   The latter includes extra work charged to FilmPrepare and the
   existing ordering barriers. Do not separately add a child span
   to its enclosing GPU frame. No pacing or audible-quality claim
   follows from these steady-tick timings.

The cache remains opt-in pending these physical checks. Near-first in the
four previously validated UHD cues and all FHD/QHD deliveries are unchanged.
