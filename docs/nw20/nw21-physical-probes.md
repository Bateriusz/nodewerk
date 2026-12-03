# NW-21: one physical capture, two different questions

Historical QHD/UHD A/B protocol for PR commit `a8ea0d1`. For the current
artifact use the [focused `c_break` protocol](nw21-c-break-profile.md).

Use the **separate** `the-cube-nw21-diagnostics-<PR head SHA>` artifact. Extract
it into a new directory. Its build receipt identifies both the public source
tree and the linked executables; the three ordinary demo packages remain
separate. No installation, compiler, administrative rights, CPU reference
render, or driver changes are needed. Use a physical desktop at least **3840×2160**, leave it active and keep each
probe in the foreground. A 4096×2160 desktop is supported: the 3840×2160
window is centered without scaling (128 pixels of unused width on each side).
Smaller controls also render in contained, unscaled windows. Run in Windows
PowerShell 5.1:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

If PresentMon 2.6.0 is already installed and authorized to collect ETW on
your machine, optionally append `-PresentMon "C:\tools\PresentMon.exe"` to
the same invocation. The default makes no ETW or screen-scanout claim.
Allow two complete plays (about 7m12s combined) plus capture/setup time.
A new `nw21-result-<id>.zip` holds logs, hashes, matched small lossless crops
and a summary, including on failure. Return this ZIP only. Large P6 RGB images
are unscaled GPU readbacks, not screenshots; add `-KeepFullFrames` only if you
want to retain all of them locally (about 0.7 GB). Keep the ZIP even if a probe
fails; do not time the failing candidate as if it were correct.

## QHD: is the seam pattern from SSAO?

At global ticks 2,962,292 and 2,963,092 (`c_pre_d`), this captures the original
filter, AO bypass, orientation-only and fractional-filter-only variants from all
three profiles. QHD's diagnostic baseline reconstructs the old filter for this
cue; the normal QHD artifact has the corrected filter. Interior and surrounding
windows match across resolutions without resampling. See [SSAO isolation](ssao-probe.md)
in the repository for the hypotheses, software validation and controls.

## UHD: what dominates the primary shader, and does reordering help?

Use the **existing physical evidence** as a gate, not software GPU-time
predictions. For four partition cues, `CSMain` is confirmed by identical DXIL
to the exact programmed scene: primary shader IDs 71 (c_pre_d), 92 (c_pre_e),
148 (c_post_aa), 169 (c_post_ab). Secondary lighting uses two authored analytic
lobes and fog, not secondary shadow rays. Primary traversal may visit eight
replicas and a 2,990-record shared cut tree, but these static numbers do not
measure actual per-frame work. Full-frame, native stage timestamps separate
this from other dispatches, including AO and compositing. The last cue is an
unmodified control.

* **Baseline:** ordinary UHD shaders and ordinary playback behavior.
* **Trace witness:** keep the nearest accepted hit, coverage, depth and normal,
  write a deterministic geometry witness instead of evaluating direct shading.
  This changes visible color and compiled work. It bounds a hypothesis, not a
  perfect subtraction or a shipping candidate.
* **Near-first:** enumerate the same replica IDs in local-ray order; slab tests,
  cut traversal math, tie-break IDs, hit, normal and shading remain unchanged.
  It may reduce unnecessary cut-tree visits, not the number of replica slab tests.
  This is a measurement candidate, **not enabled in the ordinary UHD demo**.

Three native-coordinate 96×96 software crops at each of six partition ticks
(165,888 sampled FP32 pixels) matched baseline vs near-first in all
color/depth/normal channels; the trace witness retained depth/normals. Three
additional outro crops exercised the control. This is not a physical RTX
measurement. Reproduce the optional software test with
`python tests/nw21_partition_software.py --dxc PATH --json receipt.json`
on a host with the project's existing Mesa/GLSL software test prerequisites.

The physical collector first fails closed on any unequal **whole displayed
RGBA frame hash** between baseline and near-first at seven native UHD ticks.
It then runs fixed-tick D3D12 timestamp queries: two warmup frames per tick,
seven measured frames, fresh process per variant, forward and reverse order.
Warm runs fence for timestamp collection and cannot represent playback cadence.
Finally two real WASAPI plays capture app-side QPC just after successful
Presents, without GPU timestamp queries/fences and without per-frame log I/O.
Compare clock-derived within-cue p50/p95/p99 intervals; optional PresentMon
captures actual presentation data separately. Do not select a shipping UHD
optimization without output agreement, a repeatable physical improvement in
expensive cues and no meaningful regression in controls.
