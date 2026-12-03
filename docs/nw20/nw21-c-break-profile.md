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

## What R1 taught us

On the RTX 5070 Ti, R1 at `9621ee1` matched the adjacent cues and the
first `c_break` frame, but differed at both dynamic test ticks and the
last `c_break` frame. The repeated first slow tick produced the same
different hash on re-entry. No candidate timing ran. This argues
against, but does not disprove, stale scratch as the cause.

The four downloaded Windows binaries reproduced a specific arithmetic
difference in DXIL: ordinary `CSMain` used explicit division by
1,810,289, ordered basis products and `!dx.precise` trig calls. It
normalized each 15-bit texel **before** its bilinear lerps. R1
`FilmPrepare` used fast reciprocal multiplication, reassociated angle
and basis products, and normalized **after** blending. Explicit FP32
evaluation of the dumped normalization already differs by 1 ULP at all
three divergent local action ticks. The cue and resource binding and
UAV barriers were unchanged. This establishes that R1 moved the height
math across a precision boundary; it does not on its own establish
which RTX output pixels changed first.

R2 stores the cached signed pair through a `precise` sink. The ZIP
builder checks actual pinned DXIL for the original clock/rotation DAG,
ordered basis and per-texel division. It also runs one narrow native
software D3D12 (WARP) witness at 4,917,546 with the **exact R1 prepare**,
then the precise R2 prepare, comparing 4,225 packed signed pairs against
a strict per-vertex direct consumer. No software timing, scene render,
or NV qualification is inferred from this witness.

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
   and the repeat must match its original. A mismatch prevents all
   timing. Instead, the collector automatically takes one narrowly
   scoped GPU witness at 4,917,546: compare raw FP32 primary color,
   depth and normals **before AO/compositing**, and compare the old
   and precise signed heights. It returns stage hashes and the first
   unequal signed-vertex bits, not large image files.
2. Run baseline → cache → cache → baseline, in fresh processes. At each
   physical tick, two frames are warm-ups and seven are measured.
   Compare **both** primary GPU time and enclosing GPU frame time.
   The latter includes extra work charged to FilmPrepare and the
   existing ordering barriers. Do not separately add a child span
   to its enclosing GPU frame. No pacing or audible-quality claim
   follows from these steady-tick timings.

The cache remains opt-in pending these physical checks. Near-first in the
four previously validated UHD cues and all FHD/QHD deliveries are unchanged.
