# Candytron final 1.01: Zusammenbruch 2 viewport and post-processing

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

## Limits of the initial pillow-only viewport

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

## Moving-room study: same source units, different coordinate origin

[room-and-pillow.nwgraph](room-and-pillow.nwgraph) adds the inward,
three-subdivision `walk_scene_room` with its two procedural material passes
and Label 3/Spline 78 rotation. The original pillow-only study remains
available at its original origin. The combined graph now applies the source-selected post chain described below; neither graph supplies a substitute for the missing `z1` performer.

The combined graph measures every point relative to **O = (−12, 19, 23)**.
Only the translation of the outermost common affine, the camera-position
base and the two point-light positions change by `−O`. Inner rotations,
animated offsets, directions, sizes, clipping planes and ranges stay in the
original source units. This is not a reduction in the size of the room.

For this study, vertex position is transformed by the same reflection and
quarter-unit conversion as the eye and point lights. Both `(p−O)−(e−O) = p−e`
and `(l−O)−(p−O) = l−p` preserve the mathematical inputs to the view,
camera-projected texture, attenuation and specular calculations. Normals and
directional lights do not translate. This argument applies to the present
materials; a future world-position field, noise input or other absolute
coordinate consumer must be treated separately. The common rotation is still
applied **before** its translated offset. Shifting the pillow or room alone
would be wrong.

The stock full-motion acceptance gives the room world radius at most
117.247288 and the pillow at most 66.147468. The room has 1,190 packed
vertices, the pillow 674. A CPU binary32 spot comparison at 13 spline phases
(including the room knot and adjacent phases) found 21,102 nonidentical lanes
in 72,696 eye-relative coordinates: maximum absolute component difference
9.54e−7 in renderer quarter-units. The largest point-light vector difference
was 1.91e−6; no vertex range decision changed in that sample. This is **not**
a bit-equality proof, a GPU frame comparison or full-shot qualification.

### Why this is not clip 24 (unfiltered baseline)

In a detached ordinary copy of the existing 23-cut input, append the combined
unfiltered graph (commit `fb3cdc3d`) as clip 24 with local start 0 and length 130,906. Supply a silent stock
transport with end 5,541,693 and the SHA-256 of its compiled NWAS. The stock
composition reader accepts the 24 complete cut windows and matching clock.
The actual stock whole-film lowerer then fails **before** accepting the first
bank, identically in all three render profiles:

| Extent | Combined study forecast | Bunt reservation | Bunt actual |
|---|---:|---:|---:|
| 1920×1080 | 1,420,288 | 189,269 | 239,247 |
| 2560×1440 | 1,420,288 | 189,269 | 239,247 |
| 3840×2160 | 1,420,288 | 189,269 | 239,247 |

The rejected bank is the original clip 01, `bunt.nwgraph` (28 shader roles;
largest: `RasterOutputCS`, 92,973 bytes). The **bank total**, not that one
role, exceeds the reservation. 16,777,215 source bytes are reserved in the
catalog. Reallocating fixed work to accommodate the new bank cannot silently
evict earlier footage. The shipped master remains 23 cuts, and the standalone
study is not a workaround for the failed whole-film admission.

**Options for engineering review, not implemented here:**

- Keep all four distinct image recipes and their bindings: pillow glow,
  pillow noise/glow, room glow and projected digits are not interchangeable.
  Whole-leaf reuse only helps exactly identical returned children, not
  independent geometry, materials and animation in this new shot.
- If a bounded shared implementation can reuse truly identical shader
  source while retaining separate scene/image resource identities, charge
  the common allocation once plus each distinct binding and recipe. Prove
  that the ordinary forward and repeated cut paths cannot alias different
  materials, and that transient/aggregate caps still hold. Measure the actual
  runtime role identities and costs before deciding this is enough. An engine
  or allocation change needs separate design review, not a local override.
- The original `FXWideBlur(4.5, 1, …, 4, diamond)` starts at radius 9/16
  and doubles to 9/8 then 9/4. Rounding the first tap is observably different:
  on a single white texel over black, the first diamond pass at its center,
  with four clamped bilinear samples and the existing paired RGB8 stores
  at weight 64, gives **112**. Quantizing to the nearest lower or upper
  eighth gives **128** or **96**, respectively. The two nearest eighths are
  not a substitute. Extra passes introduce intermediate rounded stores;
  merely doubling the pool changes its sampling grid and does not establish
  equivalence. This same-grid example did not establish the direct source-to-pool result. The v7 implementation below now supplies that distinct capability.

## The editable effect on the room and pillow

Only the combined graph’s `rgb_filter` and `screen_layers` differ from its
unfiltered [parent version](https://github.com/Bateriusz/nodewerk/blob/fb3cdc3d60215d78908f687eb1a00e196b397068/references/farbrausch/studies/candytron/zusammenbruch2/room-and-pillow.nwgraph).
The geometry, materials, lights, camera and beat window remain unchanged.
The source’s two no-ops feed the unchanged viewport into the main branch.
The second branch performs these operations in order:

1. Sample the 1024×1024 logical viewport directly into the 128×64 small
   pool. In the **input** grid use four offsets, left/right by 9/16, then
   up/down by 9/16 texel. Store RGB8 after each pair, weight 64.
2. On the **pool** grid use that axis/order at 9/8 texel, weight 64, then
   9/4 texel, weight 128. These are two separate writes, not another 1024²
   resample or a larger final radius at the same tap origin.
3. Subtract RGB (255,213,26), clamp at zero, then use gain 256/255. Add
   the branch to the unblurred scene at presentation. The source merge’s
   alpha register 0xae is not an RGB interpolation factor in ADD mode.
4. Multiply the screen rectangle [18,18,65536,65536] (Q16) by Label 9 /
   Spline 81. Its zero middle knot is at phase 0xbf80. RGB is independently
   animated and clamped; this is not a last-second opacity fade.

The pinned PAC places the wide call at instruction 16400 with immediates
[294912,65536,196608,65536,262144,0], the color call at 16418,
merge at 16432, Layer2D at 16458, and stores global 38 at 16462.
The paired-store operator is independently source-tested; for example a
single white input texel at (50,71) gives code **2** at pool pixel (6,4)
after the actual first stage, rather than 0 or 4 from adjacent eighths.
For a constant RGB input (32,128,64), the three stages give (32,128,64),
(32,128,64), (64,255,128); the tinted branch is (0,42,102) and the main
plus branch is (32,170,166). Inside the multiply rectangle the selected
color becomes (11,63,59) at phase 60000. These are CPU equation controls,
not frame captures. The source comparison rejects changed initial radius,
later radius, tint channel order, merge mode or Spline 81 knot.

The ordinary `nodewerkc validate` entry accepts all 28 graph nodes. The
local offline DXC developer build produces FHD (283,434 bytes) and QHD
(283,462 bytes): one seed, two taps, tint and output. The other 48 roles
match the unfiltered FHD build in both shader source and compiled bytes.
Direct UHD is rejected by the stock profile: the 132,710,400-byte output
exceeds the 67,108,864-byte plain-buffer limit. Nothing was downscaled.

The detached 24-cut **filtered** candidate reserves 1,487,360 bytes and
53 roles for the new bank; the original Bunt still needs 239,247 source
bytes but is now granted only 166,912, in all three profiles. An isolated
trial with the existing packed step table in place of Bunt’s 1,930-key
balanced code tree preserves RGB for all 174,543 legal ticks yet still
requires **179,980** bytes: **13,068 over budget**. The two other
eligible banks already fit (147,568 and 147,564 bytes). Lowering the
2,049-key threshold alone does not solve this case. No master input or
threshold was changed. Neither this result nor the standalone exports run
Studio, the Windows player, or the original. The missing performer and
the linked allocation refusal remain independent limits; no production
cut, music, original-frame matching or physical-GPU qualification is claimed.

See the original [blur helper](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L950-L986),
[stage and blend state](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genfx.cpp#L229-L345)
and [ordered tap implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genfx.cpp#L408-L503).
