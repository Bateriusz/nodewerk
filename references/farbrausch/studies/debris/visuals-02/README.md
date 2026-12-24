# Debris • Event 52, from foreground MS02 to the Rosen skyline

Open `visuals-02.nwgraph` in Studio for the street, near MS02 facade and distant Rosen shell of the original
`cam.visuals.02` shot. This is an editable scene fragment, not a reconstruction
of the cards, entire city, animated cube or complete frame.

## Source and 48 kHz clock

Adapted from [Farbrausch, fr-041 Debris](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris)
([release credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)).
The two v14 author documents, `debris_9241.k` Git blob
`c325456c7fd64acc471aae210107ad9aaa168f01` and `debris_9241_c.k`
`8d1b57b9aa7469464fd70a02102df126871fd39a`, agree on active timeline row 52,
the visible street and point-light routes below, and the 136-byte camera
spline blob.

- Row 52, lane 1, owns beats **[64,96)** with normalized source interval [0,1].
  It is distinct from Event 55, which ends at 64. At 96, Event 57 takes over.
  Integer Buzz transport (1687 samples per eighth beat at 44.1 kHz) maps
  those three boundaries 64/80/96 to 940130/1175162/1410195 presentation
  ticks. This child runs local ticks **[0,470065)**; the script boundary
  at beat 80 is not a camera reset.
- Store 1153 uses Viewport 1141, with scene 1122 and direct spline 1123.
  The two active source keys are position
  `(-91.07527924, 48.62534332, 63.13606644)` to
  `(-90.42170715, 48.38030624, 62.74517059)`, authored Euler turns
  `(.04954499,.33578655,0)` to `(.04954499,.33778656,0)`, and zoom
  1 to 1.125. The source [Viewport callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1067-L1091)
  samples that input and applies zoom to both focal axes. The Common
  representation uses the existing 2:1 viewport and source near/far
  .125/4096 in the shared chart divided by 32. Both mandatory optical
  modifier slots are identities: this route has no intervening Shaker.
  No historical x87 or raster parity is inferred.
- Scene 1122 reaches Load 1086 → Store 1414 → SceneAdd 1413 → Transform
  1412 → Load 1406 → street Store 13497. Reuse the four original 256-unit
  street surfaces of that store, but apply this scene's additional **−0.25
  source Y** (−1/128 local) before the chart. Retain the source UV0 mapping
  and all four caster exclusions. Light branch 1085 → 1039 selects ambient
  997 (RGB `0x283840`) and point 998 (`0xffffe0a0`, intensity 1.875, range
  192) with parent X translation −24. The graph uses the same chart
  `(-(x+174),y−3,z−42)/32` consistently for road, lamp and eye. Its gray
  material approximates the original concrete; the original marks,
  secondary maps, distance fog, cloud and shadow rendering are not reproduced.

### First visible MS02 wall-and-roof occurrence

Both pinned documents route Event 52 through Store 1414 → 1413 → Transform
1410 (+72 source Z) → 1403 → Transform 1398 (−112 source X, +.125 Y) →
Load 1390 → Store 18082 `s.monkeyspider2`. These two transform records match
Event 55's *separate* source parents 249 and 317, as do the common target and
inner source route. This is why the previously authored structural geometry
can be reused **without** importing Event 55's camera, lights, or street
placements.

The selected near/lower occurrence reaches 18076 → 18057 → 18035 →
18532 → 18528 → 18524 → 18521 → 18518 → 18505 → 18491 → 18465 →
18440 → 18413 → 18912 → 18909 → 18901 → 18885 → 18881 → 18879.
It reuses the 11 already edited wall/roof pieces ordered in the
[separate credits source component](../credits-street/README.md)
(foreground `ms02_south_`, walls 12256, roofs 31512) with the verified same
chart transforms, indexed by source shape IDs. This addition does not claim
the unselected repeated occurrences, other houses, windows, coincident
secondary materials, texture maps or complete scenery. Road shadow exclusions
and the earlier symbolic material approximation are retained; the original
source camera and point branch are untouched.

### A distinct distant Rosen building, not another Monkeyspider copy

Event 52 also reaches 1413 → **1409** (−48 Z) → 1401 → **1396**
(+116 X, +.125 Y) → Load 1392 → Store 1535 `s.ROSEN.cleann` →
1527 → **1521** (+46.5 X, −32 Z) → Load 1508 → Store 15230
`o.house.brownhouse` and structural mesh **15220**. Both original author
documents give the same records. The result is a static house anchor at
**(162.5,.125,−80)**, without the half-turn from the separate direction shot.

Reuse the 25 brick sections and one roof of that mesh, **eight actual face
prototypes**, not their carrier boxes. The two stock materials approximate
source owners 11956 and 31501. For every piece, the independent check
inverts its earlier Tumble occurrence and checks its actual world placement.
No inherited city vibration, transparent window/glass layers, textures
or secondary passes are included. The two MS02 material emissions now
also reflect this shot's ambient 997 (0x283840) instead of the donor
credits shot's 994 (0x203038); this is a Common lighting approximation.

With the nearer factory omitted, at the opening, midpoint and last active tick, brick section p19 is visible
in front of otherwise empty sky: FHD (900,308), (892,292), (892,276),
at depths 8.64936, 8.59340 and 8.42012. Omitting only Rosen, or retaining
it while omitting its original parent 1409, loses all three hits.
Neither these CPU controls nor the linked three-profile table gives
original-frame equivalence or shipping-master time.

### Opaque masonry around the Rosen windows

The same 15220 branch carries three original window-geometry bindings
39675, 40260 and 40279. This increment restores their 400 opaque stone
placements (12 additional shared face prototypes), all assigned material
35365 and all **noncasting**, following 40708, 40398 and 40411. They are
not 400 complete glass windows. Each is editable, positioned against the
same shell and checked against its independently placed Tumble counterpart.
The donor's base color is combined with this shot's ambient 997.

With the nearer factory omitted, the narrow masonry changes FHD samples. At opening (915,389) piece
547 covers wall 11; at midpoint (900,311) piece 412 covers wall 19; at the
last active tick (882,329) piece 466 covers wall 15. Removing the masonry
alone changes both color and depth while leaving each underlying wall in
place. The wall hit at (900,308) is unobstructed only in the same factory-omission control.

### Factwhite sits in front of Rosen, not beside it on screen

The same clean Rosen scene, 1535 → 1527, places another building through
**1522** (−28 X, +18 Z) → Load 1507 → `o.house.factwhite` 15482 → 15474.
With parents 1396 and 1409 this puts its anchor at **(88,.125,−30)**.
Its 13 original opaque brick sections (owner 12269) and two roof sections
(31501) use seven face prototypes from Tumble occurrence 110. Their actual
material/pass roster has casting enabled. The separately authored overlaid
materials, windows, secondary texture maps and trim are not represented by
opaque replacements.

This near block now genuinely hides the previously demonstrated Rosen
masonry: removing just Factwhite reveals pieces 547, 412 and 466 behind its
walls at the three FHD samples above. The Factwhite roof itself covers part
of Rosen at (938,286), (922,270), and (906,254) at the sampled times.
Rosen is still directly visible above the factory at (935,237), (931,229),
and (883,225) respectively. These are CPU geometry/occlusion observations,
not original screenshots.

### A second near city block: the clothing district

The *other* child of scene 1401 reaches **1397** (−24 X) →
Load 1389 → `s.clothes.lines` 15867. Parent 1409 supplies −48 Z;
15852 adds +.125 Y. Within that block, 15803 places
`o.h.clothing03` (Load 15791 → Store 16693) at (+4.5,0,+17):
the building anchor is **(−19.5,.125,−31)**. It does not share the
`s.ROSEN.cleann` placement or its house anchors.

The editable building uses eight wall runs (16682/16688, owner 12269),
eight sloped ledge pieces (16675/16661, owner 31212), and the opaque
roof under 16757 (owner 31501). The upper walls retain their 56.375-unit
rise and original taper; the upper ledges retain Transform 16758's
(.95,1,.94) scale and 72.375-unit rise. These are the individual
original selected surfaces, each marked for casting, not a single box
around the city block. The coincident shadow-sheet owners, glass,
window materials, brick patterns, and the other buildings in this
district are not reconstructed here. Geometry matches the five source
occurrences 121, 122, 128, 129 and 130 recorded in Tumble; their old
world translation and half-turn do not apply to this camera.

The previous frozen-pose controls remain reproducible by removing only the
new position track: the near wall replaced road at (1364,368), (1252,368)
and (1294,354). Factwhite and Rosen retain their own sight lines.

The original parent **15818** is animated: bytecode loads `KV_TIME`, evaluates
`downer`, then stores translation (parameter words 6–8). Both original author
files have mode **0 (cubic)** and source Y keys `(0,0)`,
`(0.44999998807907104,0)`, `(0.5,-0.375)` and `(1,-16)`; X and Z are zero.
Its clock is Event 52's [0,1] over [64,96), not the separate script's split
at beat 80. The [source cubic evaluator](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L1562-L1628)
uses endpoint secants and nonuniform neighboring tangents: it permits a small
initial positive Y excursion even though the first two Y keys are zero.

One stock 158-key `transform.position` track on the existing identity-scale
wall drives the 16 other original parts through ordinary parent transforms.
It preserves IDs, materials, scales, shared alignment and source-space X/Z;
chart Y ends just above −0.5 relative to the starting pose on the last active
tick. The test compares its straight-line interpolation against an independent
Hermite basis on every one of the 470,065 active ticks using the 16.16 Buzz
clock. Max error is below 0.000016 chart units. This is a trajectory-model
bound, not an x87, raster, native GPU or original-frame accuracy claim.

At FHD tick 235032, the moving upper wall replaces the fixed lower ledge at
(1252,130); at tick 470064, the wall leaves (1350,74), revealing sky. Removing
only the track restores the old occlusion. Separate witnesses check a change
at the initial cubic rise and later the upper ledge, while existing road and
adjacent buildings remain subject to the same positive/negative controls.

### Another original facade and rooftop: `o.house.monkey.brown01`

Event 52 follows the same clean Rosen branch (1413 → 1409 → 1401 → 1396 →
1392 → 1535 → 1527). Its **separate** 1523 transform (−48.5, 0, −18.75) and
Load 1504 choose `o.house.monkey.brown01` 25161 / mesh **25160** at source
**(67.5,.125,−66.75)**. The two original author documents agree on the route.
Mesh 25160 is `Center` with axis mask 5: it subtracts one mesh-wide X/Z
bounding-box midpoint, not a center per wall or roof. The retained face data
already includes that operation. Tumble job 93 uses different ancestors and a
half-turn: undo only those placements before using the Event 52 route.

The editable geometry adds **113 opaque brick sections and four metal rooftop
sections**, using 12 finite-face prototypes from that same source mesh.
They preserve shape, placement and the donor's admitted caster membership.
Owners 11956 and 31212 use the existing Common material approximations:
original brick/metal detail and other passes such as windows, decals and
secondary lighting are not reconstructed here. No new shader, light or
proxy city block was added.

At FHD, section p344 replaces distant road at (1068,385), (1069,375) and
(1069,365) at the opening, midpoint and last active sample: approximately
5.795/5.788/5.780 local units instead of 9.977/9.972/9.966. Roof section
p2055 fills previous sky at (1145,272), (1149,255) and (1153,237).
Removing the building restores the prior owners; omitting its original
−48 Z city parent does not preserve the checked foreground results. Previously
checked MS02, Factwhite and clothing-district sight lines remain independently
observable.

### Another near-right building: `o.h.clothing04` and `downer2`

The sibling path in the clothing district is source anim **15819** →
Transform **15805** (−32, 0, +17.5) → Load **15794** → Store **16151** →
meshes **16139**. Scene parents (−24, +.125, −48) put its anchor at
**(−56,.125,−30.5)**. Tumble job 132 contributes only the unchanged finite
surfaces (retaining their centered geometry); its own world placement
and half-turn are removed before using the Event 52 parent transforms.

The study adds eight brick wall pieces (owner 12256), four metal ledges
(31212) and one opaque roof piece (31580) from nine finite-face prototypes.
All 13 retain the admitted caster membership. The Common material
approximations are not the original texture or glass passes.

Both original author documents load `KV_TIME`, evaluate `downer2` and
write translation words 6–8. Its mode-0 cubic Y keys are
`(0,0), (.6499999761581421,0), (.699999988079071,0), (1,16)`; X and Z
do not move. This is separate from the sinking `downer` track on
Clothing03. A 159-key stock position track on an existing Clothing04
wall drives the other 12 rigid pieces with the same Event 52 [64,96)
Buzz clock. The motion briefly dips below the initial pose then rises;
the independently evaluated Hermite source trajectory bounds the error
below 0.00005 chart units at all 470,065 active ticks.

In FHD stock CPU samples, the near-right wall replaces street at
(1761,503) at the opening and (1703,420) at tick 411307. At the final
active tick 470064, p5 replaces the frozen-pose p13 at (1694,497), and p13
fills the previously clear sky at (1778,109). Removing the 13 parts restores
street/sky. Omitting the original −48 Z city parent produces different
depths, not the same composition. One existing Clothing03 ledge receives
the new shadow at the final tick, while both previously checked foreground
owners and depths are unchanged. None of these sparse checks establishes
full-renderer fidelity or a shipping-master integration.

### Clothing02 rises from the mid-distance

The original Clothing02 house is a different occurrence from Clothing03
and Clothing04: 15831 → 15817 → 15801 → animated Transform **15793**
→ Transform **15781** (+27,0,−10) → Marker 15773 → Load 15766 →
Store 16157 and mesh **16156**. Its Event 52 source anchor is
**(+3,+.125,−58)**. Both original author documents select `downer2`
on 15793 with translation words 6–8. The scene marker records that
transform for other consumers without replacing the house mesh; its
separate rope use remains out of scope.

The editable house adds ten original brick wall parts (owners 12262,
12269 and 12260), four metal ledges (31212), and the opaque roof (31613).
All 15 preserve the admitted shadow casting of the thirteen finite-face
recipes from Tumble job 120 (eleven new, two reused), but not Tumble's
distinct world transform or half-turn. The moving identity-scale wall carries the other 14 parts
with the same independently tested local `downer2` offset knots as
Clothing04, at the Clothing02 anchor. This is the opaque shell, not its
textured windows, secondary passes, ornaments or companion rope draw.

At FHD, p2 replaces street at (1198,371) at tick 0 (4.6756 instead of
10.9714 units). The moved upper wall p2 replaces sky at (1225,214) at
tick 411307 and (1226,232) at tick 470064. Removing the shell restores
road/sky; freezing just the house leaves both upper pixels clear. At
(1195,352), the last active pose shows lower wall p20 while the frozen
pose shows upper wall p2. When Clothing03 alone is omitted, its previously
checked road pixels now reveal the distinct Clothing02 wall in between; both
must be removed to recover the road. Omitting the original −48 Z city parent
is a distinct wrong placement. These are sparse stock CPU observations, not
released-player or original-frame likeness evidence.

## Evidence and bounds

Run `python references/farbrausch/studies/debris/visuals-02/check.py` from the
repository root. It runs the actual stock `nodewerkc validate`, independently
tracks foreground owners via the stock CPU renderer, verifies Studio
edit/Save/reopen/Undo, and lowers an ordinary three-cue **disposable
composition** in all FHD/QHD/UHD profiles. The phase-correct Event 55 input
is reused from the existing typed prefix witness, followed by Event 52
at master tick 940130 and local zero. Each profile lowers ten shader roles
with a distinct linked scene owner for Event 52 and actual ordered
preparation, refit, rendering and shared composition commands. This is
source and command lowering, not compiled DXIL, rendered frames, player
playback or a shipping-master change.

At FHD (960,900), roof `ms02_south_18823_8` is the foreground owner
at local ticks 0/235032/470064, with depths 0.62332/0.63771/0.65064 (local units).
Remove only the 11 facade pieces and the previously checked road depths
2.30103/2.37036/2.43522 reappear with distinct RGB. The matching controls
also distinguish wall `18821_1` at (1320,800) and roof `18857_10` at
(1680,1010), while the unoccluded street at (960,540) is unchanged by
facade omission. Skipping the source street parent gives distinctly nearer
depths there. Last interior row 1019 still hits, while row 1020 is black
outside the aperture. Vertical half-angle tangent changes from .5 to .4444445.
These are CPU/source witnesses, not original-frame image matching.

Do not insert a proxy for the missing moving cube: Event 52 loads store
1382, whose own rotation/translation path reaches **Explode 1295**
(operator `0x134`), not the simpler Event 55 box. Credits cards,
the separate source post 10474 and other visible branches remain open.
The canonical text cards are 1079/1078/1092 (material 1279, depth-tested
moving world geometry and screen blend `D+S-D*S`),
not the alternate timeline script discussed below. The canonical clothing
lines are the 25 material-bearing ChainLine draws under 15832 → 16568 →
16567. Their marker 1 is reached through source parent 15793 and its
`downer2` curve, which is not the house's `downer` curve: the former rises
16 source units, the house sinks 16. The stock ordered-ribbon contract takes
only static marker matrices. No frozen rope, overlay title, or post substitute
was added.

The overlapping author-timeline records for script operators 80, 109 and
108 are enabled but only reachable from the alternate `root_` (82) in
both source documents, **not** from canonical `root` (666 → 665 → 664).
The source [root resolver](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkkzeug.cpp#L6664-L6684)
selects `root`/`root_0` or `root_<number>`, and its
[export-set event filter](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkkzeug.cpp#L8045-L8069)
requires reachability as well as an enabled row. Do not count this alternate
script as a missing canonical layer from the timeline alone. The released
EXE was not used to verify this result. The alternate text uses its own
viewport depth clear and material 52 (`m.font.01`, flags `0x2202`: additive
RGB, read-only depth and two-sided draw), not the stock title alpha-over.

This addition does not touch the existing Event 55 integration
writer, the shipping master/score/catalog, cloud, Sunset, workflows or
engine. Count no new shipping coverage until the actual master is adopted.
