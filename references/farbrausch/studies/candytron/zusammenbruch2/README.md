# Candytron final 1.01: Zusammenbruch 2, pillow and animated viewport

Open [viewport.nwgraph](viewport.nwgraph) as an independent Studio graph. This
is the pillow branch of the original shot, not a reconstruction of the entire
shot. It has no score, audio node or dependency on an output image. It does not
replace a production child or extend the shipped master.

**What to inspect.** The viewport starts rolled and changes its orientation relative to the
pillow's two-pass procedural surface. The source camera moves independently
of its orientation. Move along local ticks 0–130,905, or edit the eye and Euler
curves on the camera separately. Source beat 248 starts at master tick
5,410,787; beat 254 starts at 5,541,693. Both conversions use 20,045 original
44.1 kHz samples per beat and integer ceiling into the 48 kHz master clock.
The callback adds Spline 79 to the Label 33 position and Spline 80 to the
base Euler angles: the roll at entry is **0x5000 Q16 radians**, not zero.

The graph shares the seed-123 nine-extrusion pillow geometry and two material
passes with the [Rotate Josie source](../../../../../samples/candytron/rotate_josie_fx.nwgraph).
The geometry and raw texture recipes are reused; the other shot's camera,
pillow placement, light bank, repetitions and post-processing are not. One
pillow inherits the local and common shot transforms. Two points and one
directional light retain their P/D/P order, independent diffuse/ambient/
specular colors, range and amplitude. No motion is baked as sampled frames.
The isolated viewport intentionally outputs the unfiltered raster; the
renderer’s required secondary RGB branch has zero gain. It is not the final
blur, merge or late multiply.

## Limits of this increment

- The source also draws the animated `z1` performer and the moving
  `walk_scene_room`. Neither is represented by a substitute. Keep the existing
  [character work](https://github.com/Bateriusz/nodewerk/pull/293) separate.
- A local candidate with the exact editable Water room cage, its own Label 3 /
  Spline 78 and the source global-38 parents fails stock hierarchy admission.
  At callback entry the refined room has 1,190 packed vertices: row 540
  `(-0.33328608, 0.02885302, 0.41567028)` maps to
  `(-78.460754, 64.975687, 107.106531)`, radius **147.816572** in the
  original world origin. 144 packed rows exceed 128. This is a geometric
  witness, not evidence that the certifier is wrong. The stock bound is
  unchanged. No timeline or fidelity credit is taken for the excluded room.
- The authored diamond blur includes radius 9/16 (before 9/8 and 9/4).
  The stock signed-eighth tap rows do not encode that first coordinate;
  rounding is not a source match. The source tint/merge/blender are not
  presented here as a faithful final effect.

## Whole-demo bookkeeping

The existing production graph links 23 of the 29 contiguous source callbacks;
some of those already-linked children are studies, not equivalent frames.
The six unlinked intervals are:

| Beat range (exclusive end) | Source chain |
|---|---|
| 248–254 | zusammenbruch2 (this isolated component only) |
| 254–264.8125 | zusammenbruch3 |
| 264.8125–280 | blau_raum_fx1 |
| 280–344 | blau_raum_fx5 |
| 344–410 | babe_sprung_scene_fx1 |
| 410–443.375 | real_end |

Beat 443.375 is the end of the last authored branch; the script also sets
SystemBeatMax to 420. Neither is an observed executable stop. Starting a
player, completing this component or counting source cuts does not establish
artistic fidelity. See the [earlier shot-level gaps](../../../../../samples/candytron/SOURCE-MAP.md).

## Reproduce

From the repository root:

```sh
python tools/nodewerkc.py validate references/farbrausch/studies/candytron/zusammenbruch2/viewport.nwgraph
python references/farbrausch/studies/candytron/zusammenbruch2/check_source.py /path/to/candytron_final_064.csl
```

The optional local comparison verifies the source hash, continuity of all 29
cuts, this exact window, the camera's independent authored knots, the
pillow/global placement and the light types/channel order. The stock scene
planner admits 674 vertices, 4,032 indices and two ordered draws on one pillow.
Source admission and offline package compilation do not establish native
playback, original-frame equivalence or physical-GPU results.

Provenance: Farbrausch and contributors, Candytron final project data,
[CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).
The editable surface, transforms and curves are adaptations. Source:
[pillow](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2013-L2032),
[shot and lights](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2411-L2457),
[splines](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3882-L3903),
[callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4350-L4359).
