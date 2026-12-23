# Debris Event 82 — a source-linked town section and optical turn

Silent standalone editable visual study of fr-041 Debris (visuals and
direction by theunitedstatesofamerica/fiver2 and Farbrausch).
[Author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
raw project, texture, program, music or movie is redistributed.

The editable Event 82 study uses ordinary Common. The 27-cut montage
links a [byte-identical sibling](../../../../../samples/debris-village-study/noise-82-town.nwgraph)
for the selected opaque source interval, not a complete reconstruction.
No
runtime operator, CZ4, retained, history, custom material or
whole-film source verifier changed. The only scene represented is a
real opaque subset; the sky, remaining town groups, texture/lighting
parity and any historical image/post effects are not copied as proxies.

## Real duration, camera and geometry

Both pinned v14 author files independently select the one active
row 82, cam.noise.01n, for [536,560) beats within the open
[160,784) area. Only debris_9241.k opts into Buzz at 196 BPM
(1687 original 44.1kHz samples/eighth beat); its absolute 48kHz
source window is [7873585,8226134), duration 352549 ticks (~7.345 s).
The second author's BuzzTiming=0 corroborates the exact selected
scene, paths and source parameters, not the sampled beat clock.
No playback-speed or host timer substitution.

Store 5460 → Viewport 5451 directly binds six-key Euler/zoom spline
5443 (SHA dce3cf9808d903bddc707634af30dac833591a035bc22c9c74d6641b11d6e3f1).
The closed author phase is full [0,1] with no Shaker; use ordinary
stock layered_zoom V3 with identity arguments for both modifier
slots. Range is .125/4096 under the same reflected-X/32 chart,
physical 2:1 crop, six genuine key poses and scale 1.25→3. All 352549
phase samples compare against original integer Buzz: maximum
absolute stock normalized phase error 2.998393028974533e−6 at tick
2132. This is not a claim of exact x87 or original per-pixel rendering.

- Selected original house: 5442 → 5410 → 5388 → 5361 → 19724 →
  19717 → 19707 → 19691 → 19678. Four true brick wall pieces
  (19623–19626), dominant roof 19632, and three roof detail
  pieces 19627–19629. These are literal source cuboids, not
  boxes estimating missing shapes. Cube flag4 is bottom-Y;
  direct source UV-only operators 19665/19667/19666 use channel
  5→5, not geometry offsets. Center 19707 raw integer mask is
  (0,5), i.e. **X/Z centering**, no Y centering. The complete
  author input has eight geometrically identical secondary copies
  verified for the bounds, though their materials are not
  emitted. Offset by midpoint (−50,−39) before the genuine
  origin scale 1.25 and parent (+154,0,−12). The historically
  reused copy in another camera is not an allowed transform
  fallback. Source material owners 12050/31512/31580 use explicitly
  scoped matte Common colors rather than original textures.
- Four additional placements of the same original house shell are visible
  to the source scene via `5423 → 5748 → 5747`. In placement / uniform
  mesh scale / mesh load order these are **5741/5731/5721** (−¼ turn,
  −154,0,168; ×1.375), **5744/5734/5723** (+¼, 88,0,−28; ×1.375),
  **5745/5735/5724** (+¼, 36,0,136; ×1.25) and **5746/5736/5725**
  (+¼, 16,0,170; ×1.25). Each load resolves to store 19724 in both
  original projects. Apply X/Z center to the mesh, scale about its local
  origin, then rotate and translate. Reflect X in the Nodewerk chart;
  quarter-turn yaw changes sign. The 32 added placements share the eight
  editable primitive hulls and their matte material adaptation, but have
  independent instance IDs and transforms.
- A distinct building occurrence **5743 → 5733 → 5722 → store 19995**
  now contributes a four-level stepped facade. The selected branch
  19980 → 19967 → 20285 → 20276 leads to roof material 31501
  (20195–20198) and wall material 12048 (20199–20201 and 20184).
  All eight are original bottom-Y cuboids. The three TransEx wrappers
  20261, 20262 and 20202 use raw channel selectors 5→5 (UV-only) and do not move a wall.
  There is **no** Mesh_Center in this branch. Apply the mesh's distinct
  (1, 1.125, 1) scale, then the scene translation (−72, 0, 182), before
  reflected-X/32 conversion. Brick and roof colors are matte adaptations
  of the named owners, not recovered source texture samples.
  The rest of building 5743 and the sky are still absent.
- The separate **5742 → 5732 → 5719 → store 19382** loads
  `o.house.more01`. Under Add 19380, its first eight opaque groups
  contribute 22 literal bottom-Y cuboids: walls, roof slabs and the
  raised border. They belong to material owners 12269, 12051, 31613,
  31580 and 12141. The source TransformEx wrappers have raw channel
  selectors 5→5, so their scale/offset is not applied to geometry.
  Each box retains its own yaw (0 or +¼), then the gain 1.375, the
  separate scene yaw ¾ turn and translation (−116,0,−72), before
  reflected-X/32 conversion. The two source turns cancel for pieces
  with box yaw +¼; other shapes retain +90° in the reflected chart.
  This is a matte material translation, including the lighter brick
  border, not the original texture or light response. The separate
  source overlay 19359 and windows 19379 are omitted. The separate
  19969 donor at the other building adds only the verified closed pieces
  below, not its separate windows, trim or masked layers.
  [Source-event and dependency ledger](../visual-source-ledger.md).
- The street cluster **5726 → 5720 → 5718 → 5614 → 5610**
  adds the distinct MS03 house at scene transform 5600 and mesh load
  5592 → store 18752. This takes the entire opaque group under 18747:
  seven authentic bottom-Y primitives with owners 12050/31501 give
  nine occurrences. The additions (12,0,56) and (5,0,−18) belong to
  the two scene transforms, not the mesh UV origins. Repeats 18692
  and 18694 each retain exactly two instances: identity and a ½ turn
  around the source mesh origin. The (0,0,−6) displacement at 18711
  applies **after** the 18694 repeat. TransformEx 18737–18740 changes
  only the selected texture coordinates. The separate material/overlay
  group 18749, the other three houses and clothes-line root 5717
  are not included. Brick and roof remain matte material adaptations.
- The same street cluster contributes the full chosen opaque
  wall/roof branches of two additional houses, MS01 and MS05. MS01
  follows 5603 → 5594 → 18292 → 18273 → 18244 with three source
  cuboids and five placements. Repeat 18159 supplies both opposite
  wall pairs. MS05 follows 5602 → 5593 → 18318 → 18305 → 18294
  with six cuboids and ten placements. Repeats 18198 and 18174
  supply separate opposite pairs; the (9,0,−2) displacement at
  18197 follows the second repeat and the same offset at 18176
  places its separate roof slab. The original MS05 scene turn is
  +¼; instead of adding it to a box center, transform each
  occurrence around its mesh origin and translate by the exact
  5602 and 5726 placements. These are geometry controls using the
  actual material identities, not original window/overlay/post
  passes.
- MS02 under 5604 → 5590 → 18912 → 18909 now contributes the
  authentic closed walls 18852/18855 and roof 18857. The brick owner
  is 12256, the roof owner 31512; both use already scoped matte
  translation, not source texture. Their outer scene turn is +¼
  with the exact two source translations 5604 and 5726.
  TransformEx 18876/18877 remains a UV-only input.
  The four other opaque branches 18853, 18854, 18851 and 18856
  each add their exact two closed boxes. In Farbrausch's
  [pinned opcode table](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/player_demo/demo_oplist.cpp),
  **0xA6 is Mesh_Center**; Mesh_DeleteFaces is 0x93. The earlier label
  was incorrect. The observed (0,1) changes only the X midpoint of
  the whole two-copy bounds after Repeat (0x95), not face topology.
  The actual X strides are 12, 36.25, 60.5 and 36.25. Both projects
  confirm matching secondary overlay geometry with different UV
  flags; the matte translation does not render this overlay.
  Window and trim stores 18902/18903 still use distinct source
  assemblies including Multiply2 and are not represented.
- The separate **5743 → 5733 → 5722 → 19995 → 19980 → 19969 →
  20670 → 20668** occurrence now carries 11 exact closed annex pieces.
  The 20660/20659 branches have UV-only transforms; the selected 20661
  branches add (−16.125,0,0) before the enclosing 5743 placement and Y
  gain 1.125. The closed 20574 and 20575 walls each keep two repeats,
  centered on **Z** after a 40 or 36 source-unit step (0xA6 mask 4).
  Retain both +¼ walls and actual roof placements/material identities;
  the 12046 brick uses the same matte translation as 12050, not the
  original texture. No source geometry from 19967 is reused as an annex.
  The distinct 20643 material group, masked 20658, windows 20666, trim
  20667 and other 19968/19970/19971 branches remain out of scope.
- Actual ground: 5740→5730→13497, with its own −.125 source Y
  and exact four coplanar 256×256 grids (not the Event 72
  moving road). Reuse original UV endpoints (99,0)→(3,96)
  as one-sided finite surfaces. Two actual point sources
  5379/5385 under −24 X; only 5379 has shadow flag2. Road
  stays noncasting; source ambient 5380 is used with the matte
  adaptation. No city/wire/foreground pixels inferred beyond
  these genuine selected layers.

## Bounded actual tests

Stock nodewerkc validate passes (126 graph nodes, one primary HLSL,
no diagnostics, semantic SHA-256
b97abee0490aed520898015b1073f5f81fac557b17e890f1cd16ea5aec88c72a).
Ordinary FHD leaf/source admission and actual portable linked
emission produce CSMain/FilmPrepare/FilmRefit and 17,984 B of
prepared scratch, with closed V3, finite-receiver and selected
point-caster roles. The preceding MS03-only leaf (exact graph SHA-256
`9e1b782a8e49fbcc459ef8ee19750d97617d102994a7d1bbbeaac38b5865092a`)
passed ordinary `compile-package` with Linux DXC 1.8 dev 4662-416fab6b
and `inspect --allow-dev` (93,391 bytes). This is not an output for the
new MS01/MS05 graph. It is not a shipping package, executable, physical
playback or full profile integration.

At actual FHD CPU pixel centers before the MS03 foreground insertion:
- tick 0 (440,342), wall19625 at depth 7.1089735. Removing the
  actual Center mask makes it empty, not the same house.
- tick 58758 (20,286), original roof detail19627 at 6.5324294.
- tick 117516 (384,342), wall19624 at 7.3876356.
- last tick 352548 (888,762), road_0_1 at 3.2865776; fixing the
  zoom wrongly yields 1.3693926. A separate finite top rail
  verifies exact source road UV and underside/caster exclusion.
  Outer 2:1 matte still black.

The added walls replace three previous misses: at tick 0 (762,378)
belongs to 5744, and at tick 176274 (929,408) and (463,412)
belong to 5745 and 5746. All three expose wall 19623. Removing the
instances changes both color and depth. Substituting ×1.25 for 5744's
source ×1.375 moves depth at the first pixel from 5.490899 to 5.572938.
For 5741 a separate downward world-space ray hits asymmetric roof detail
19627 instead of road; this is **not** evidence of camera visibility.

All eight newly added 5743 pieces have a separately identified FHD sample
in the actual camera. Seven rays previously missed; at tick 165000, (136,424)
now hits 20201 in front of wall 5746_19623. The two brick tones at that pixel
change only slightly, so its evidence is chiefly depth and ownership. At tick
235000, (227,74), roof 20195 has depth 4.623968; removing the Y-only gain
changes depth to 4.038918. See `receipt.json` for all eight sample coordinates,
colors, depths and prior owners. These changes do not assert frame-wide fidelity.

At tick 0, the added occurrence 5742 owns the camera ray at FHD pixel
(1860,230) through wall 19292 (depth 1.804348); that ray saw sky before.
Each of the 22 pieces also passes a specific downward world-space
ownership/depth check against the unchanged scene without the new
group. These are geometric witness rays, not camera visibility
assertions for the other 21 pieces. No frame-wide fidelity is claimed.

Five new MS03 faces own source-camera samples and all nine occurrences
have downward world-space owners. The restored nearer walls also correctly
occlude three historical FHD witnesses. For example, pixel (440,342) at
tick 0 changes from wall 19625 at 7.108974 to the second 18670 occurrence at
3.102326. Moving the 18670 repeat's second copy back to the first
center presents the wrong wall at depth 3.431214 instead of 2.934130 at
pixel (313,362), tick 0. Previous controls are still exercised against
the same scene without only MS03; `receipt.json` records the new
ownership separately.

Two MS01 walls and three MS05 faces have actual FHD source-camera
ownership. All five replace rays that previously saw the background.
All 15 added parts have independent downward world-space probes;
no camera visibility is claimed for the other ten pieces. The new
ownership is in `ms01_ms05_camera_samples` and `ms01_ms05_world_samples`
in the receipt; older MS03 controls retain their original scope.

In the preceding three-piece MS02 extension, FHD tick 0 pixel (24,169) owns real
wall 18855 at depth 3.109518; before it was a miss. All three new
pieces have independently checked world-space ownership and the other
two make no camera-visibility claim. All eight now-restored centering
placements have separate world-space owners, not new camera witnesses.
Omitting centering changes the first pair ray from 18853_0 to 18856_0.
The new stock FHD source-witness pixel (0,353) at tick 180000 now hits
20574_0 at depth 3.192621 instead of the clear color; omitting its original
Z-centering moves the same ray depth to 2.237879. The other ten additions
claim only isolated world-space ownership, not actual camera samples.
The parent Event82 phase, camera, time range and all previous geometry
remain unchanged. A separate local geometry bank adds one level to the
historical bank, without changing any engine recursion limit. Existing
older controls run on their respective previous geometry scopes. The linked
master leaf is byte-identical to this updated study. Its existing
27-cut whole-link receipt describes the initial leaf on #412 head
`61f93211ee14de3c397157049822a303eeb90978`; only ordinary
current FHD leaf/source lowering was repeated for this increment.

Run in an exact clean Nodewerk source checkout:
```
python -B event82.py --repo /path/to/clean/nodewerk --inputs /path/to/both/author/k
python -B check.py --repo /path/to/clean/nodewerk --inputs /path/to/both/author/k --graph noise-82-town.nwgraph
python -B /path/to/clean/nodewerk/tools/nodewerkc.py validate noise-82-town.nwgraph
```

The linked master gains only the genuine selected layers of this
352549-tick interval. No other source gap is filled, and this is not
a substitute for the earlier cropped shot or later qualification.
FHD structural checks only; no new QHD/UHD package, hardware or
hosted workflow proof.


## Exact sky and clouds: separate renderer requirement, not included

Both original project blobs resolve viewport 5451 → scene 5442 →
placement 5432 → scale 5409 → load 5387 → store 10692. This is the
original `o.sky.04n` occurrence, not the later Hund sky:

- The interior sphere is 10622 (opcode 0x84, 37×22 subdivisions), through
  10652 (0xa3), material 10693 (`m.sky.04`), its source bitmap tree
  10687 → 10675, UV transform 10674, scale 10682 and scene 10691.
  The sphere generator uses local radius 0.5. Scaling by 2048 then 4
  and applying the ordinary chart (/32) yields nominal radius 128 and
  shifted center Y = −20.625; original row vertices reach below −148.
  The Event82 viewport's far depth is 128 in the same chart. Keep the
  original clipping, faceted surface and spherical UV/texture evaluation;
  do not shrink, center on the eye or reuse Hund's color controls.
- The same 10692 store separately owns two instances of planar Grid
  10620 through Multiply 10663 and one of Grid 10621 through 10662.
  They have independent SRT, dimensions and materials 10744
  (`m_clouds03`) and 10738 (`m_clouds04`), with the original procedural
  texture rooted at 10727. Preserve all three corner/UV charts and
  their effective material order instead of inheriting Hund's recipe.

Stock `unlit_uv.latitude_sky` admits a concentric sphere/subtract shell
and computes a smooth latitude/horizon/detail color. It does not evaluate
this finite original mesh and bitmap tree. `ordered_planar_layers`
requires that registered sky shell and an explicitly derived affine
support and ordered add/subtract texture/glow rows. Neither capability
establishes parity for Event82 simply because it supports the Hund
adaptation. A reusable renderer task must retain bounded source geometry
(or prove equivalence of a source-specific mapping), evaluate the
independently recovered texture/blend contracts, and verify clipped
angular/UV samples of the dome and all three planes. Approve that
separately before production activation. No renderer option, bound or
shared engine file is changed in this study.
