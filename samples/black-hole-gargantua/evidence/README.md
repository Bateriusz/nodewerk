# The Bent Horizon: source-bound CPU evidence

## Refinement: gas and docking shape

[Refinement comparison](refinement.png) alternates rows: the first complete
visual pass is above, this revision below. All six frames were rendered at
**208×117 actual pixels** using the same stock CPU oracle, camera, sample
ticks and raster, then scaled 2× for the sheet. Left is the near-edge-on
horizon at tick 3,606,800, middle the wheel at 7,700,000, and right an
oblique approach at 11,700,000. The subtle bright-strand displacement and
softer outer glow should be assessed against the dark central shadow, not
against a cropped colour swatch. Open docking supports are physical
signed-distance subtractions, not patterned shading.

The [refinement receipt](refinement.json) binds the source, exact NW-25
score, these frames, and three additional samples during an uncut
off-axis camera move. The [three successive views](off-axis.png) are real crops from a
416×234 diagnostic raster shown at 2×, not stand-ins. The continuously
evaluated apparent-image normal follows the camera within the authored
angle; this is a property of the proxy and not ray-bending validation.
Screenshots and sampled movement are not full playback acceptance.
The design keeps the same scene object count, ray-step budget and media
ceiling. The maximum static work accounting for the opening chapter
rises from 153,275 to 173,479 units as the new displacement and voids
enter the field. This is a conservative admission counter, not measured
frame timing or a promise of RTX performance.

## Historical first-pass comparison

[First visual comparison](comparison.png) compares the earlier rebased
film (top) with the first complete visual pass (bottom) at the same three
approved score ticks. They are the same 144×81 raster, scaled 2× by
nearest-neighbor for legibility. There is no retiming, beauty compositing,
or independent render-engine substitution. Exact earlier PPM and graph
digests appear in the [historical receipt](receipt.json).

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
  --width 208 --height 117 --tick 3606800 7700000 11700000
```

The optional reduced-raster reference captures are not video inputs.
Validate and compile the unmodified source at its native extent.
Windows delivery, physical RTX playback, audio synchronization judged
over the full run, and independent artwork acceptance remain separate.
