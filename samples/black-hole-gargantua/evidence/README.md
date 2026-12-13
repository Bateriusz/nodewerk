# The Bent Horizon: source-bound CPU evidence

[Matched comparison](comparison.png) compares the earlier rebased film
(top) with the new editable graphs (bottom) at the same three approved
score ticks. They are the same 144×81 raster, widened 2× by nearest-neighbor
for legibility. There is no retiming, beauty compositing, or independent
render-engine substitution. Exact PPM and graph digests appear in the
[receipt](receipt.json). The work is a complete first procedural visual
pass, not a likeness or release sign-off.

- **3,606,800:** nearly edge-on field. The raised band is broader and less
  segmented than in the historical film; its dimmer counterpart is below
  the thin horizontal plane. The vehicle passes behind the shadow/disk in
  this shot, rather than intruding into its left edge.
- **6,750,000:** the hot disk and the wheel read independently. The near
  camera leaves visible parallax between the wheel and the brighter distance.
- **7,700,000:** the module gaps, docking axis and spars read in silhouette.
  The source still reads as stylized hard-surface geometry at inspection
  distance; actual likeness and material quality need playback review.

The geometry/track receipt measures twelve evaluated positions and
module spacing across the orbit, a constant path radius without animated
scale, both chapter boundaries, and a projection of the wheel at
representative shot midpoints. Projection confirms framing, not material
visibility or an exact gravitational orbit. The hot disk’s apparent
images are artistic proxies and their separation at extreme views is
a known limitation. The backdrop stars are geometric, not lensed rays.

## Repeat the actual comparison

From the root after staging the new film, use the same commands and
ticks on the exact historical checkout cited in the [sample guide](../README.md):

```sh
python samples/black-hole-gargantua/project.py capture \
  build/gargantua-edit/black-hole-gargantua.nwgraph build/gargantua-frames \
  --width 144 --height 81 --tick 3606800 6750000 7700000
```

The optional reduced-raster reference captures are not video inputs.
Validate and compile the unmodified source at its native extent.
Windows delivery, physical RTX playback, audio synchronization judged
over the full run, and independent artwork acceptance remain separate.
