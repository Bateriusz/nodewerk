# The Bent Horizon: source-bound CPU evidence

## Current reauthoring: five 640 × 360 preview frames

[preview-sheet.png](preview-sheet.png) tiles five stock CPU oracle frames of
the current source at ticks 540000, 3606800, 8106000, 14470800 and 20472656.
The individual files are [preview-01.png](preview-01.png) through
[preview-05.png](preview-05.png). They are the ordinary 16:9 preview raster
(640 × 360) from the unchanged 1920 × 1080 production profile; screenshots and
sampled stills are not full playback acceptance. Reproduce one with:

```sh
python samples/black-hole-gargantua/project.py capture \
  build/gargantua-edit/black-hole-gargantua.nwgraph build/gargantua-preview \
  --width 640 --height 360 --tick 3606800
```

The reauthoring keeps the exact NW-25 score, the three score-aligned clips,
the fifteen shot cuts, the rigid twelve-module wheel and the open docking
spine. It layers a bright photon-ring assembly and lensed-star arc fragments
in the camera-facing frame, 24 differentially rotating displaced filament
rings, an ecliptic star band and eight point lights over rounded pressure
pods, twelve radial trusses, cabin windows and hub beacons. The older
receipts and comparisons below remain historical source-bound records of the
earlier composition; their hashes are not claims about this revision.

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
