# NW-21: ordinary UHD playback after R2 promotion

The RTX 5070 Ti native UHD R2 receipt matched all seven final RGBA8 frames and
re-entry, and measured lower GPU time at both difficult ticks. Only the measured
c_break CSMain (127) and FilmPrepare (128) DXIL now replace the ordinary UHD
entries. The pinned Windows delivery gate verifies those exact bytes, the
unchanged 226 remaining shader blobs, the resource/schedule/parameter projection,
the 33,800-byte alias interval and the complete FHD/QHD NWP digests.

For the separate **c_break_playback** artifact, extract to a fresh directory.
On the same RTX setup, use a single foreground run on a monitor whose desktop
fits 3840×2160. A 4096×2160 desktop is fine. Leave the window focused and do not
press Escape. It runs the complete audio-driven demo once (roughly four minutes
including setup) using the same UHD EXE and native render path as normal playback,
with in-memory application Present-return timings. No PresentMon, fixed-tick
reruns, or frame dumps are needed.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Return only the small `nw21-result-<id>.zip` printed by the script, including if
playback fails. It contains the exact bound receipt, stdout/stderr and summary.
Normal completion requires all 15 cues, closing caption, known NWAS4 score,
actual native UHD and no audio underruns or clock discontinuities.

For comparable numbers, use adjacent successful application Present returns in
cue 8 (c_break). Both audio ticks must be within the inclusive window. The
nearest-rank p50/p95 values are in milliseconds and do not measure display
scanout. The closest earlier pre-cache playback run is the historical
`play-near-first` record on the same RTX model:

| Range in audio ticks | Samples | p50 ms | p95 ms |
| --- | ---: | ---: | ---: |
| 4,608,011–6,418,299 (whole cue) | 573 | 66.5072 | 84.0818 |
| 4,800,000–5,100,000 | 74 | 83.2833 | 84.6139 |
| 5,450,000–5,600,000 | 61 | 49.9804 | 51.6267 |

## Historical fixed-tick A/B procedure (R1/R2 only)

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

### Previous narrow measurement

At PR commit `4a07f5f`, the RTX 5070 Ti at native 3840×2160 supplied
these medians of seven warmed GPU frames, without the prototype:

| Global tick | FilmPrepare + all GPU work | Primary (shader 127) | Primary share |
|---:|---:|---:|---:|
| 4,917,546 | 76.36976 ms | 66.249984 ms | 86.75% |
| 5,513,701 | 44.81088 ms | 36.7576 ms | 82.03% |

Nearby prior app Present-return medians were about 83.3 and 50.0 ms.
Those are not GPU timestamps or scanout, but the GPU primary is the
dominant measured contributor and accounts for most of each slow window.

### What R1 taught us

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

### R2 opt-in cache and controls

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

### Comparison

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
