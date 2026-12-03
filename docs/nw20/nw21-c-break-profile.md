# NW-21: focused native UHD `c_break` GPU capture

Unzip the separate `the-cube-nw21-diagnostics-<PR head SHA>` artifact to a
fresh directory. On an attached screen with a desktop of at least 3840×2160,
leave this one probe in the foreground. 4096×2160 is supported without image
scaling. From that directory in Windows PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Return **only `nw21-result-<id>.zip`**, including on failure. Expect a short
capture (seconds after graphics initialization); there is no music playback,
QHD check, full demo, or PresentMon recording. The archive has the exact
build receipt, raw GPU timestamps and warm per-dispatch medians.

## What this measures

The package is byte-identical to the ordinary UHD export at this PR head.
At each of 4,917,546 and 5,513,701, two native frames warm the path and seven
are measured. No rendering shader is substituted. `c_break` primary is
`CSMain` (instruction 486, shader 127), prepared by 128/129, then
postprocessing 130–147, composition 228 and the display path. Compare all
spans and the encompassing GPU frame; do not sum overlapping spans that
already measure a containing interval.

Existing owner RTX playback QPC intervals ending at these ticks were
83.27 and 50.50 ms; nearby same-cue windows measured baseline → near-first
medians 83.30 → 83.28 ms (4.80–5.10M) and 49.95 → 49.98 ms (5.45–5.60M).
They are app Present-return intervals, not GPU measurements or scanout.
If the ordinary primary dominates the GPU work and accounts for the slow
window, test a 65×65 height cache separately against exact matched output
and total GPU time including preparation/barriers. Otherwise measure
frame-slot fence and DXGI Present separately. Neither path is diagnosed
by timing shader structure or software render alone.

## Already qualified rest of the film

The QHD fractional AO result and the FHD/UHD integer controls are retained.
The four promoted UHD primaries come from the physically compared
`near-first` arm, not the trace witness. Ordinary packaging checks their
exact historical Windows DXIL, the other 224 shader blobs, the unchanged
score and the exact FHD/QHD production packages before this diagnostic
artifact is uploaded.

The physical c_pre_d regression witness at tick 2,798,143 remains in the
comparison: whole-frame medians 41.24→41.54 and 41.15→41.39 ms in the two
orders; primary 33.39→33.61 and 33.25→33.43 ms. Some other difficult ticks
gained about 24–31% whole-frame; this is not a uniform speedup. Whole-frame
display hashes matched at all seven measured ticks on RTX. The eight
controlled software shader rays additionally exercise masked cut rejection,
grazing, one-ULP misses and exact seam ties. This was not a second hardware
validation.
