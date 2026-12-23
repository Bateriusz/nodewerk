# Candytron source and product mapping

Reference: Farbrausch **fr-030: Candytron**, `genthree/data/candytron_final_064.csl`
at `8c8f82c2ae01133370e649bbc05916e7aceecadd`.

| Product input | Source/consumer relationship | Delivery boundary |
| --- | --- | --- |
| `bunt.nwgraph`, first clip `[0,174542)` | Same fifteen-node editable source as `samples/candytron-opening/bunt.nwgraph`; two ordered quad subdivisions, nested SRT, source camera, point light, ordered materials and late color | Actual source-derived raster implementation; native and visual comparison remain required |
| Six GlowRects and mip chain | Original procedural material sequence, camera-normal UV inputs | Procedurally generated GPU images; no stored source bitmap |
| `030` glyph material | Original camera-position projection and ordered second material pass | Fresh polygon contours substitute for Arial; full font fidelity remains open |
| 1,930 late-color steps | [Layer after the viewport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1504-L1520), [Spline 13](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3551-L3557), [cubic consumer](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmisc.cpp#L454-L511) | Converted finite editable keys; not five live cubic controls |
| `start004.nwgraph`, clips 02/08/11 | Source-selected subdivision and three room SRT stages, fixed camera, two ordered materials, point/directional lights and rational-clock projected X; finite v3 RGB branch added before the retained Spline 11 step layer | Ordinary editable source under the existing child name; actor/material, complete effects, original-driver and font fidelity remain open |
| `start003.nwgraph`, clips 03/09 | Source-selected room, fixed 4:3 camera, editable key-3 actor cage, Label 43/Spline 6 motion, two source point lamps, Spline 8 projected X and Spline 7 late color | Editable grouped raster v6 through the ordinary compiler. Original-driver image fidelity remains open |
| `start01.nwgraph`, clips 04/07/10 | Source-selected room, fixed 4:3 view, editable key-4 actor cage, Label 44/Spline 3 rotation, two directional lamps, Spline 5 projected X and Spline 4 late color | Editable grouped raster v8 with three independent cue origins. Original-driver image fidelity remains open |
| `rotate_josie_fx.nwgraph`, beats 152–179.4375 | Key-7 Babe, seed-123 extruded pillow, shared rotating light bank, independent Euler eye/view and RGB filter | Editable ordered raster source with original half-open cut, source material and original-driver comparison boundaries below |
| `blau_raum_fx8.nwgraph`, `blau_raum_fx8_2.nwgraph`, beats 184–216 | Exact selected key-5 Babe cage, pillow and signed position-scaled room; hierarchical source TCB transforms, D,D,P lights, five image owners, radial post and late layers | Editable Render11/RPT7 revision-2 pair; exact font coverage and compiled/native comparison remain open |
| `start02.nwgraph`, clips 05/12 | Source-selected room, fixed 4:3 view, editable key-5 actor cage, Label 45/Spline 0 translation, two source point lamps, Spline 2 projected X, Spline 1 late color and the initial FXColor addition | Editable grouped raster v7 through the ordinary compiler. Original-driver image fidelity remains open |
| `start.nwgraph`, clip 06 | Editable room and two independently translated copies of the shared 72-placement carrier bank, three ordered lights, look-at camera, RGB pre-add and the Spline 17 late layer | Grouped raster v9 uses the ordinary package and link path. Original-driver appearance remains open |
| `water.nwgraph`, beats 216–232 | Room and actor travel with two independent translations and ordered RGB8 post | Partial, see [Water](#water-source-schedule) |
| `bday.nwgraph`, beats 232–245.375 | Inward room, viewport and two ordered passes | Partial, see [Bday](#bday-room) |
| `zusammenbruch.nwgraph`, beats 245.375–248 | Spline 48 room turn, fixed camera, four source lights and ordered room post | Partial, see [Zusammenbruch](#zusammenbruch-room) |
| Other five clips and five children | Existing authored environment, camera and color studies | Geometry, actors, textures and effects are still incomplete |
| `neutral-clock.song.json` | Independently authored marker score, endpoint 5,410,787 | Transport aid, not the original soundtrack |

The complete original demo is not implemented. Existing timing coverage is not
visual fidelity. The old physical transport observation and owner visual
rejection remain historical; they do not qualify the current raster children.

The [opening source documentation](../candytron-opening/README.md) records the
light color conversion, material ordering, procedural glyph substitution and
4:3 framing. The [wire contract](../../docs/nwp-format-v1.md) and
[direct/linked proof](../../docs/ci/bunt-film-native.md) describe their executable
consumers. Those implementation and diagnostic sources are not additional
product scenes or a change to the original master chronology.

Project data attribution: Farbrausch and contributors, [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).
The procedural mesh adaptation retains its separate BSD notice in
`tools/nw06_raster_mesh.py`.

## start003 room, actor and returning cue

The editable room uses the `fightclubraum` subdivision and two material
passes, the replacement room transform and the post-assembly Y translation
`0x0000.f082`. The viewport uses position
`(1.15625, 1.1953125, -0.9489898681640625)`, angles
`(0.3141021728515625, 5.48828125, 0)` and zoom `1.94921875`, in the centered
4:3 view. The projected `030` material uses the existing procedural polygon
glyph. [Source room, lights, viewport and FX](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2907-L2945)

| Master cue | Source beats | Master ticks | Room local ticks |
| --- | --- | --- | --- |
| `clip_03` | [24, 40) | [523625, 872708) | [0, 349083) |
| `clip_09` | [86, 86.6875) | [1876322, 1891321) | [349083, 364082) |

Both callbacks restart their spline phase. The signed Q16 label-7 X runs
from 32,750 toward 165,614 on the source sample clock. The stock linear
projection approximates the two-key Spline 8 cubic within 0.001525 UV,
about 0.39 source texel. The late label-9 color uses editable RGB8 step
keys, 1,474 and 1,272 runs counted independently in the two local windows.
The continuous black run crossing the boundary leaves 2,745 stored keys.
They model
Spline 7's four keys and tension `0xd000` with nearest-even conversion
and clamping. The original x87 byte equivalence remains unverified.
[Spline keys](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3518-L3532) ·
[First callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4193-L4200) ·
[Returning callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4409-L4416)

The far and near point rows use the stock v2 light operator. The renderer
evaluates both points on the actor. The nearest transformed room vertex is
16.09085 units from the near point, beyond its 14.375-unit range. The earlier
room-only study sampled 1,426 visible room points with identical modeled
light input. The finite raster filter preserves the ordered color, blur,
tint and additive merge branch with stock taps and gain code 216 for the
source tint stage. Exact effect parity and original-driver comparisons remain open.

The actor is derived from the fixed key-3 pose of Candytron’s Babe mesh,
originally modeled and animated by gizmo for Farbrausch. The pinned program
selects keys `[3,3]` with phase zero, static material global 43 and Label 43.
The editable recipe preserves source-wound control faces and pre-skin UVs
with positions extracted after the fixed pose. It uses the stock cage’s
round-to-nearest-even subdivision and two levels. The resulting oriented
quads correspond to the source at the measured geometry tolerance, with
3,710 changed triangulation diagonals. The source mesh and Candytron project
data are provided under CC BY 3.0 at the pinned revision above. [Credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/fr030_final_readme.txt#L24-L32) · [License](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE) · [Owner scope](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7683855446)

Each callback starts Label 43/Spline 6 at its own local phase zero. The
stock affine v3 interpolation keeps the fixed cage and changes the actor
transform. The source arithmetic comparison over both half-open windows
measured at most one Q16 turn unit per rotation lane. The room projection,
late multiplier and master clocks retain the prior authored inputs.

The current `start003.nwgraph` SHA-256 is
`d7beaeafe0491a44d2dcba6e849d2d3f8eb56be6eeff295a1d0d2192f9702dbc`.
The historical room-only graph SHA-256 is
`95a5f7b90d422a2f8c37bfed9221f4acce89fce067bb881f50b9e809314b7b16`.
The master SHA-256 at start003 adoption was
`d834d96ead86a2f9b9c5c6ac811e486b3b244e0eae487dd2aa2d70eeefd83a41`.
The earlier room increment set `clip_09.local_start`; the authored actor
increment leaves the master byte-identical.
The original marker score ends at tick 4,712,621. The #215 source comparison
reopens its three historical authorities and 135-role v4 composition from
Git. The pre-adoption Studio receipt independently authenticated its enrolled
source kit and 163-role whole linked program with the section actor.

### Scoped native observation and R2 receiving

The original focused observation stopped on the isolated-room float-bit
comparison and retains that result. A separate receiving result accepted the
same archived observation under the reviewed High R2 criterion: each complete
room-frame pair must have finite normalized RGB, an absolute difference no
greater than `1/255` per channel, at most one RGB8 code after nearest-even
conversion, and exact opaque alpha. The direct/master joins, actor and light
contrasts, source and resource checks retain their original predicates.
[R2 decision](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7687125566) ·
[Astra receiving](https://github.com/Bateriusz/nodewerk/pull/248#pullrequestreview-6324616172) ·
[Sol receiving](https://github.com/Bateriusz/nodewerk/pull/248#pullrequestreview-6324639682)

This acceptance covers the reviewed sampled observations; it does not claim
float-bit equality, original-driver image fidelity or a completed film.
The temporary focused proof is retired after receiving. Its original source,
failed observation and separate R2 result remain preserved with the review
evidence. The shipping graphs, master and score are unchanged by that cleanup.

## start01 room, key-4 actor and three cues

The original Babe model and animation are credited to **gizmo** for
Farbrausch. The Candytron data at
`8c8f82c2ae01133370e649bbc05916e7aceecadd` is licensed under **CC BY 3.0**.
The source selects fixed keys `[4,4]` at phase zero and static material 43.
This adaptation retains an editable control cage with fixed posed and
transformed positions, pre-skin UV0, source winding and reciprocal topology.
The two stock subdivision passes produce 14,840 vertices and 89,040 indices
from 884 control positions and 970 faces. The source comparison paired all
14,840 oriented quads. Maximum measured errors were 0.000000987 units for XYZ,
0.000000954 for UV and 0.016871° for normals. Stock triangulation changes
3,710 quad diagonals.
[Selected chain](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2944-L3000) ·
[Credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/fr030_final_readme.txt#L24-L32) ·
[License](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE) ·
[Adaptation scope](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7697070137)

The authoring graph uses half-scale world coordinates for the actor, room
and camera. It halves the first scale and every translation in each affine
chain, halves the camera position and clip distances, and doubles only the
camera-position material scale. The source Label 44 track rotates the actor.
The world conversion preserves the projected positions, clip ratios, UVs and
directional lighting in the CPU expression comparison. It keeps the actual
room within the existing finite bounds. The unscaled source pose is the
basis of the cage comparison above.

The fixed source viewport retains centered 4:3 content. Both source
directional lamps reach each mesh group. The room keeps the two ordered
procedural materials, including camera-position projection with the
independently authored `030` polygon glyph. Grouped raster v8 applies the
128×64 pool filter with the source black initial addition, input gain
256/255, five four-tap passes at weight codes 64/91/64/64/102, subtract tint
`(191,134,210)`, output gain 160/255 and additive recombination. A separate
late layer multiplies by the RGB converted from Spline 4 into 4,322 step
keys. Spline 3 rotates the Label 44 actor and Spline 5 moves projected X
from Q16 32750 to −112659. The editable color/clock conversion and
4:3 framing are documented adaptations. Original x87 bytes, original-driver
appearance and exact font reproduction remain open.

| Master cue | Source beats | Master ticks | Room local ticks |
| --- | --- | --- | --- |
| `clip_04` | [40, 56) | [872708, 1221791) | [0, 349083) |
| `clip_07` | [84.5, 85.1875) | [1843596, 1858595) | [349083, 364082) |
| `clip_10` | [86.6875, 87.4375) | [1891321, 1907685) | [364082, 380446) |

Derive source time from the absolute master sample clock before evaluating
each callback’s independent phase. Clip 07’s first displayed tick
quantizes to Q16 phase 1. Its source window still has a separate reset
origin. The two returning clips change only their local start values.
[First callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4185-L4191) ·
[Clip 07 callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4249-L4255) ·
[Clip 10 callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4417-L4423)

## start02 room, key-5 actor and returning cue

Start02 uses the Farbrausch Candytron project at
`8c8f82c2ae01133370e649bbc05916e7aceecadd`. The original Babe model and animation
are credited to **gizmo**. The project data is licensed under **CC BY 3.0**. This
adaptation converts the source-selected fixed key-5 pose into one editable
indexed control cage, with posed and transformed XYZ, pre-skin UV0, source winding
and reciprocal half-edge and crease topology. The ordinary two-level stock
subdivision generates 14,840 vertices and 89,040 indices from 884 control points
and 970 faces. The source comparison paired all 14,840 oriented quads. Maximum
observed deviations were 0.000001019 scene units for XYZ, 0.000000954 for UV and
0.009445° for normals. Stock triangulation changes 3,710 quad diagonals.
[Source and effects](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3002-L3055) · [Credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/fr030_final_readme.txt#L24-L32) · [License](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE) · [Owner scope](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7692283239)

The editable room retains the nested source transforms, two ordered room
materials, shared actor materials, source-selected camera and both point lamps.
The viewport uses a centered 4:3 frame and the projected `030` uses the existing
polygon glyph. Spline 0 translates the actor at Label 45. Spline 2 moves the
projected X coordinate and Spline 1 generates 2,951 editable RGB step keys.
The grouped raster v7 filter uses a 128×64 pool, adds RGB `(11, 0, 0)` before
input gain and the first store, then applies the five source tap passes,
subtracts `(200, 101, 159)`, applies gain `472/255` and adds the result back to
the retained base before late color multiplication. The finite clock and color
conversion use the stock Q16 and editable RGB8 representations. Original x87
arithmetic, original-driver image fidelity and exact font reproduction remain open.

| Master cue | Source beats | Master ticks | Room local ticks |
| --- | --- | --- | --- |
| `clip_05` | [56, 72) | [1221791, 1570874) | [0, 349083) |
| `clip_12` | [88, 89) | [1919957, 1941775) | [349083, 370901) |

Both callbacks restart their phase. The returning cue uses local start 349083.
Global cuts and the marker score retain their existing timing.
[First callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4177-L4184) · [Returning callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4257-L4263)

## start004 projected-material clock: portable source witness

From the repository root, run `python -B samples/candytron/verify_start004_clock.py`
and `python -B samples/candytron/test_candytron_start004_controls.py`. The first
command reads the real connected master, no-track Bunt donor and admitted live
start004 raster source,
independently checks **379,082 displayed ticks**, and reports signed pre-wrap
values separately from wrapped coordinates. Add `--fr-project PATH` to verify
the original Git blob (not a line-ending-converted copy); it is not included
or fetched. With an extracted source kit, pass the matching Nodewerk checkout
as `--sdk-root PATH` to the verifier. These programs are not export inputs.

Source: the [two Spline 12 keys](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3547-L3550),
[first cut](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4201-L4208),
[two returns and reset](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4434-L4464).
The label-7 matrix belongs to the projected glyph in pass 1 (zero-based),
stage 0. For a selected child tick, first reconstruct the absolute master
tick: `begin + (child_tick - local_begin)`. The source clock takes one floor
after that addition. Independently rounding the two components yields a
spurious phase of −6 at the start of the second short return, instead of +1.

This is an exact rational clock and **ideal** two-key pre-wrap translation,
not a bit-for-bit model of GenSpline's floating-point interpolation and
signed conversion. The stock late-layer multiplier is black at every sampled
entry and last tick; a wrapped sampler also masks integer-period errors.
Neither a black frame nor the wrapped result certifies the raw clock.

The donor authority is the complete [qualified Bunt opening graph](https://github.com/Bateriusz/nodewerk/blob/f62341039c856b4b9dc079176ca41bdcd002de82/samples/candytron-opening/bunt.nwgraph), not selected fields or a second local copy.
The current 388,579-byte v5 child is pinned to SHA-256
`7e8cd5e81913b59c34b58957448530993e468130b98f4bf60c4198e443302b8b`.
The historical 243,376-byte v4 section actor retains its own SHA-256
`76dc95d8b3f294eab111d4f3b78f59a4596d7fc03a69bfadfe1b5d26c66c7837`.
Its auxiliary group retains the room projection track and late layer from
the 229,136-byte historical v3 source at SHA-256
`168adfbb4a36140a6b7a5280df357a7a38ed7e74a41a1398f0b50d644b8f7617`, adopted by
[issue #203](https://github.com/Bateriusz/nodewerk/issues/203).
The historical `nw.render.raster_passes@3.0.0` operator comes from
[PR #202](https://github.com/Bateriusz/nodewerk/pull/202). Relative to the
mixed-light v2 child from [issue #194](https://github.com/Bateriusz/nodewerk/issues/194),
the only semantic changes are the render version and one `rgb_filter` string.
It retains the reviewed directional light and the explicit parent-transform
correction to the point position. Geometry, camera, projection and late color
remain the source established by
[issue #184](https://github.com/Bateriusz/nodewerk/issues/184).
The sample verifier inspects its actual second-pass track and unchanged late
layer. It authenticates SHA-256 over Git LF bytes, then parses those same
bytes. It also accepts a uniform CRLF checkout by converting
CRLF to LF; mixed endings, bare CR, BOM and all other byte changes fail.
These pins describe this source witness only, not a restriction on future
authorized scene edits. Requalify the witness when changing its baseline.

The independent repository portable and native owners still retrieve the
original sixteen inputs from Git commit `36c29016f85bb150cdd8e0b1576df3211851ca7e`,
tree `bd8472120bdc6277427c98033891ba1f74a2e1eb`, and check the unchanged
`source-authority.json`. Historical `original[STOCK]` remains the
[pre-increment SDF child](https://github.com/Bateriusz/nodewerk/blob/c29149e338f11e21e99acb80f4177b8fd39b2ed6/samples/candytron/start004.nwgraph),
SHA-256 `48864d448e0d44cf677b56dce2016ace6df8e614b4d45198616d20e39eda60e4`,
and supplies the independent original Spline 11 oracle. The current master,
other thirteen children and score retain their fifteen exact live-path
checks against that authority. Only the live start004 child has the separate
admitted pin. The repository witnesses independently authenticate the
229,132-byte `fixtures/nw06/raster-spatial/source-filter.nwgraph`, SHA-256
`c2f42ac2d87b3310d156be065af23f122b3bba30c62d837f4244d61b2074fa9d`, before
requiring exact equality after its two output settings change from 64×48 to
1920×1080. Editing both the live child and fixture cannot reseal these pins.
The immutable 228,651-byte mixed-light v2 reference remains
`fixtures/nw06/raster-lighting/source-room-linked.nwgraph`, SHA-256
`c60926656921fc80d2e819bbb79e34fc5c106e07cff4b736eb1c30d315d045f1`.
It independently supplies the legacy colored and white controls.
The original manifest is not resealed to describe the replacement. The old
228,324-byte projection fixture retains SHA-256
`ef79d55112a9ae93afbbf845928a406512a1b670245cc945c85277363fd29576` and remains
the historical point-light input for projection and legacy shader/digest
checks. Its reference bytes and `legacy-shaders.json` are unchanged.

## Source-derived start004 Babe cage

The [source chain](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2835-L2851)
selects key 10 at phase zero, transforms it in object space and runs two
subdivision passes before calculating normals. The Nodewerk cage uses the
post-transform position and original pre-skin UV0 records. The extraction
preserves the 884 representative IDs and 970 visible face rings, with 3,710
explicitly paired corners and zero crease masks. Original equal-endpoint edges
and disconnected fans sharing a position remain distinct where their topology
requires. The existing runtime Label 42 track supplies the occurrence-local
motion. The authored example adds no skeletal runtime operation.

Farbrausch released the *fr-030: Candytron* project data, including gizmo's
Babe mesh, under CC BY 3.0. The original `genthree/data/babe.mesh` at commit
`8c8f82c2ae01133370e649bbc05916e7aceecadd` is Git blob
`ae2262aaf58179035a16e898f7d8bb71c670eb95`, SHA-256
`c3c4a29cec3938e1b7e06d21c40b44651fdae5c9f8cd9f3c3fce4626442aa803`.
Changes in this derivation include fixed-pose extraction, generic subdivision
rounding and different triangulation anchors for 3,710 output quads. The
recipe remains editable as part of the graph and compiles to 14,840 vertices
and 89,040 index words. [Source notice](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE) · [Original credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/fr030_final_readme.txt#L24-L32) · [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)

The independent source comparison pairs every oriented output quad and eight
corresponding fallback normals. It measured at most 0.021563° normal error
and a 1.030e−6 combined position/UV distance. Ten sampled source/candidate
ticks gave at most 57 differing pixel centers in the unoccluded two-sided
triangle union in viewport `(240,0,1440,1080)`. This measure uses geometry,
camera and motion only. [Source pilot](https://github.com/Bateriusz/nodewerk/issues/234#issuecomment-7675874285) · [Adoption bounds](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7676772689)

The separate v5 current authority authenticates the staged shipping source,
the 57-role direct graph and the 185-role linked master. It binds the same
immutable cage pair to the three existing `start004` occurrences. The frozen
v4 direct, linked and pre-adoption current master receipts keep their 58,
135 and 163 roles and their original source identities.

## Finite RGB branch and retained evidence

The live source adopts the independently pinned R2 filter recipe described in
the [shared operator contract](../../docs/nw06-raster-spatial.md) and
[sample recipe](README.md#finite-source-rgb-filter). The 128×64 branch has
input gain 256, five ordered four-tap passes with weight codes
`[64,91,64,64,102]`, subtract tint `[196,139,215]` and output gain 212.
The shared exact RGB8 sampling/stores and per-channel saturation apply; the
graded branch is added to the preserved room before the unchanged late layer.
Two fixed 128×64 RGBA8 textures add 65,536 raw scratch bytes. The source
introduces no runtime fork, clock change, optional shader-int64 operation,
cross-frame history or original media.

The native projection witness keeps distinct source authorities:

| Role | Source authority | Captures |
| --- | --- | ---: |
| White direct, projection-disabled and alias-linked motion controls | Fixed mixed-light v2 reference with the prescribed white-layer and disabled-track edits | 19 |
| Neutral and neutral endpoint edit | Existing independent v1 neutral source | 2 |
| Current actual-color direct and real-name current-master linked | Exact admitted v3 child and unchanged complete master/peers/score | 2 |
| Offline `legacy-color` and `legacy-color-linked` references | Fixed mixed-light v2 reference with its real late layer | 0 |

Nine ordinary packages supply the seven capture sessions and 23 frames.
The original role order, first captures, 360-second work deadline, 5000 ms
fence and 30-second cleanup remain. The v2 colored-to-white, white-to-disabled
and neutral endpoint comparisons keep their complete compiled-role
predicates. The old output-IR proof remains attached to v2 direct output
slot 28 and linked slot 56. The current v3 direct and linked packages instead
use the existing complete source reconstruction and closed ownership proof,
with seven fresh source-role replays each. Their 27 direct and 104 linked
unchanged source roles must retain their v2 compiled bytes. Same-stage wrong
tap and wrong material-role donors must be structurally admitted and then
rejected by that source-byte comparison.

The current direct tick 87270 and master tick 261812 must produce exactly
equal pixels. Comparing their v3 result to old v2 white is cross-version
sanity only; it cannot assign a difference solely to the late multiplier or
establish filter accuracy. `actual_color.rgb8` records the inherited source
multiplier at that tick, not a uniform frame color. The two current frames
do not establish native image coverage of all three returns. Historical
source ownership separately bound occurrences 1, 7 and 10 (zero-based),
all twenty cues, unchanged origins and the unchanged compiled score
`63f1da31492c6f4bae415df090bfdd55fb3c0c82fc4f6eccdc3d4d1ee0c5e023`.

## Export and acceptance boundary

The current compile closure has nineteen inputs including the master, seventeen children
and marker score. Cataloged documentation and source-kit tools do not add
runtime scenes. Studio edit/reopen/compile/restore and the existing three
profile real-DXC/C++ tests retain their neutral controls and separately
exercise the current production source. Direct start004 FHD/QHD export uses
the procedural player template. Direct UHD requires a 132,710,400-byte output
buffer and must fail its existing 67,108,864-byte bound without publishing a
package or PE; the source itself remains editable.

The complete current master uses the existing CFA1 whole-film profile route
for FHD/QHD/UHD. The named UHD Windows authoring transaction stages the current
`sample.candytron` catalog source kit and calls ordinary `nodewerkc export`
with `--render-profile 2160p` and a separate `--film-build-dir`. That ordinary
film-player build enables audio, while the procedural template/checker build
keeps audio disabled. Its real PE, embedded NWP, composition report, actual
`--verify-assets` output, build facts, source ownership and native package
checker result require independent checks. The production distributor
separately verifies the current-main three-profile downloads. These route
requirements do not record successful current Windows or native execution.

The room remains partial. Source material, complete effects, framebuffer gamma,
original-driver quantization, the original font and soundtrack remain open. The bounded ambient/diffuse
light model does not establish original-driver pixel parity. Historical
point-only, mixed-light and physical transport records keep their exact
tested-source scope, including the owner's prior visual rejection. Current
native/export qualification, full image, physical playback and audiovisual
acceptance retain their separate obligations. Full-production acceptance
and #113 remain open.

## Start clip 06 room and repeated carriers

`start.nwgraph` serves master `[1570874,1843596)`, local `[0,272722)` and
source beats `[72,84.5)`. The camera tracks a fixed target against world +Y
while Spline 16 moves the eye. Spline 15 moves the room. Splines 18 and 19
move the two `daten` branches independently. They share the procedural
carrier mesh, GlowRect texture and immutable 72-placement bank. The five
nested source repeat counts are 3, 2, 2, 3 and 2. Each owner keeps a separate
outer SRT, position track and indirect argument buffer. [Initializer and
ordered effects](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3056-L3113) · [Callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4216-L4226)

The carrier uses its original 10-quad cube and unlit smooth blend. Its mesh
starts with zero normals and neither the zero-count subdivision nor the
transform creates normals. The material's camera-normal texture transform
maps that value to the center of the GlowRect. The room starts with 16 quads
and subdivides three times to 1,024 quads. It preserves signed pre-scale,
winding, separated cube-face UV charts and whole-fan sine-weighted normals.
The room draws its lit glow base and additive camera-position-projected
`030` pass in order. The glyph uses the established editable contours. [Carrier](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1378-L1408) · [Room](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1877-L1892) · [Room materials](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1454-L1488)

Positions, point ranges and lens planes use a uniform quarter-unit scale.
The camera-position UV scale compensates for that change. The two point
rows and one directional row preserve authored order and independent RGB
channels. Four packed binary32 cubics round their offsets to nearest-even
Q18 in quarter units before adding callback bases. The phase derives from
the absolute sample clock and the half-open cue. The same clock evaluates
Spline 17 into 393 editable RGB8 step keys after the spatial chain. The
RGB8 chain adds `(11,0,0)` first, applies five ordered four-tap passes,
subtracts `(200,101,159)`, and adds the gained result to centered 4:3 content
before the late multiply. The four callback curves and late-color conversion
model original fixed-point operation order. Historical x87 rounding, Arial
glyph shape, legacy rendering and original playback remain separate comparisons.


## Rotate Josie source schedule

The source scene interval is `[3,316,289, 3,914,912)` at 48 kHz. The renderer
uses local `[0, 598,623)` with the original 147/160 sample clock, 20,045
samples per beat and beat origin 152. Spline 32 owns the shared rotor, 33 the
room rotation, 34 the eye, 35 the independent Euler radians, 36 the late
multiply, and 37/38 the two private carrier translations. Read the original
spline lanes at signed Q16 before adding each callback base. Positions and
near/far use quarter-world units and one consistent X reflection; source
linear scales remain dimensionless. [Original graph](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1990-L2084) · [Original callbacks](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4265-L4276)

`actor_cage` carries the one-level key-7 controls. `pillow_cage` carries the
44 pre-subdivision controls and 42 oriented quads from seed 123, selected
face 5 and nine extrusion steps. Both retain editable UVs and reciprocal
source half-edge ranks, with subdivision and finite normal generation in the
ordinary cage evaluator. The 16 draw rows submit each actor and pillow's
passes in their original three-pair order, then the two `daten` draws and the
room. Both `daten` draws share their generated prototype, material and
72-placement bank. The five frame draw owners retain nine private argument
slices. The actor second pass preserves source normal magnitude. The pillow
second pass explicitly normalizes. [Mesh and pass design](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7715024246)

The 1024-square scene leaves material blending in the original order, then
seeds a 256-square pool, runs three fixed tap rows and stores RGB8 tint before
bilinear recombination and the late multiply. Two independent material
recipes retain the source sine-noise transfer. `030` uses the existing
editable glyph-outline approximation. The source-owned predictions concern
geometry, controls, ordered source-color equations and stock consumers.
Original raster-driver precision, full-frame native image comparison and
physical playback remain open. [Final design and normal-state binding](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7715285790)

Clip 17 uses the intro's light channel order, not the material channel order.
The [two LightScene calls](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2004-L2012)
match the 30-word rows at byte offsets 45,492 and 45,612 in the pinned PAC.
[GenLight::Set](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmaterial.cpp#L204-L232)
passes the light lanes in Z,Y,X order. For `light1`, ambient `#ff000028`
therefore contributes (40,0,0)/256 and specular `#ffe0ffc0` contributes
(192,255,224)/256 before the lamp gain of 11826/65536. The room's first
pass takes the ambient term; the actor and pillow first passes use the
specular term. Both diffuse triples and all three triples of `light0` are
red/blue symmetric. Neither material colors nor engine RGB semantics change.

## Paired blue-room source schedule

The paired adoption is bound to the accepted [High R2](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7722525406),
the required [RPT7 aspect correction R2.1](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7722674809),
and [coordinator readiness](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7722776628).
The original project remains the pinned Farbrausch Candytron source above.
Its source data are CC BY 3.0; the Babe mesh and animation are credited to
**gizmo**. The GenThree procedural equations retain their separate BSD
attribution in `tools/nw06_raster_mesh.py`.

| Editable child | Master ticks, half-open | Source beats | View and late layers |
| --- | --- | --- | --- |
| `blau_raum_fx8.nwgraph` | `[4014455,4363538)` | `[184,200)` | Eye callback 86, transform callbacks 82–84, smooth Merge, add callback 85 |
| `blau_raum_fx8_2.nwgraph` | `[4363538,4712621)` | `[200,216)` | Fixed eye/Euler view, transform callbacks 67–69, add Merge, add 70 then multiply 71 |

Both children start at local tick zero and have duration 349,083 ticks.
They derive source sample as `floor(master_tick*147/160)`, then beat Q16 as
`floor(sample*65536/20045)`. Phase is the quantized position in the authored
sixteen-beat cut. Curves retain their explicit source tension and continuity,
including the nonzero values in callbacks 83–86. Modern evaluation has
defined binary32 rounding and signed Q16 callback results; it does not claim
the original x87 execution's pixel identity.

The actor is the actual packed-offset-15487 Babe with fixed keys `[5,5]`
and two subdivisions. The selected RNG state is `6e4a5c0c`, with 1,593 draws
and exit `b9514556`. It is distinct from Rotate Josie's key-7 actor and the
other later key-5 selection. The pillow reuses the already received seed-123
source cage. The room uses the received seed-120, ratio-151, two-subdivision
extrusion of the 2-by-2-by-2 source cube. Its post-emission position scale
is signed Q16 `[-65281,-41943,-65281]`; its normal, UV and index channels
remain unchanged. The source CalcNormals wrapper computes smooth normals
regardless of the ignored argument; it does not produce zero normals.

| Prototype | Final vertices | Final indices | Attribute contract |
| --- | ---: | ---: | --- |
| Actor | 14,840 | 89,040 | Source-order Cage2; actor second material preserves normal magnitude |
| Pillow | 674 | 4,032 | Source-order Cage2; five placements share the mesh and two-pass material |
| Room | 1,346 | 8,064 | Cage3 scales stored positions once; retained normals are normalized by the material |

Four placement groups produce seven placement slices and fourteen ordered
draws. Actor and pillows inherit Label 26, with the four repeated pillows
using powers one through four of their local translation bank. The room
retains its inner and Label 28 outer transforms. A common translation is
their parent. Lights are ordered directional, directional, point in world
space and do not inherit either animated parent or the pillow bank.

`GenLight::Set` maps source B,G,R divided by 256 before amplitude. The
authored pair follows that wrapper, while MatLight keeps source R,G,B
divided by 256. Untouched material defaults remain exactly white and mask
65535; explicitly written masks are 1, and all three lights use mask 1.
The earlier assumption that source RGB text could be passed unchanged to
every light is superseded. The Rotate correction above came after the
paired adoption. Earlier observations cover the original Rotate bytes only.

There are five explicit 256-square image owners, each with nine mip levels.
Actor and pillow pass zero share their common flat/GlowRect producer. Their
second passes retain their different sine-noise recipes. Room pass zero
uses cubic noise and two ordered `farb`/`rausch` glyph layers. Room pass one
uses absolute noise per octave with amplitude 7.09375 and gamma one.
Winning MatTexTrans writes are assigned by their actual pass argument:
room pass zero scale is `10516/65536`; pass one scale is `2656/65536`.

The eight lowercase polygon outlines are fresh approximations. The source
Bitmap_Text wrapper supplies the second size operand as GDI font width and
the first as height; the authored text preserves that order and the integer
pixel origins. Exact Arial metrics and antialiased GDI coverage remain
unreceived. No font binary or precomputed texture is embedded.

The scene remains 1024 square. The 128-by-64 post branch performs seed,
quarter X, quarter Y, four radial Crashzoom passes and tint. Presentation
Merge samples the centered 4:3 viewport selected by the original screen
target; no extra 1024-square Merge plane is allocated. Merge and each
covered Layer2D operation have separate logical Q8 stores. Add and multiply
retain their order. The source Merge alpha is not repurposed as an RGB gain.
RPT7 revision 2 stores canonical aspect words `(4,3)` in its 144-byte header;
both independent readers and emitted output derive the same viewport and
checked reduced bilinear denominator.

Each prepared leaf has 29 resources, 32 roots, 93 shader roles and a
2,128-byte RPT7 table. CPU preparation received the complete new pair in
11.50 seconds with peak process RSS 74,980 KiB, under one CPU. Actor payload
bytes equal the received stock result. An independent binary64 product
rounded to binary32 verifies every room position and retains the other
channels. The first expectation incorrectly retained negative zero in three
coordinates; the corrected expectation follows Cage3's canonical positive
zero rule. Both results are preserved. An outward interval certificate
admits every placement and its point-light distance over the entire cut.
This evidence does not compile shaders or execute a device. A subsequent
complete FHD source/structural receipt retains all twenty clips, with 212
resources, 202 roots and 631 shader roles. Both independent readers accept
the package, and all 445 retained peer/compositor roles match their prior
source hashes. The 3,841,963 HLSL bytes fit the complete mixed-mode reservation
and 16 MiB cap. The public composition entry reserves the entire catalog
before any source validation can refine a mesh. [Full catalog and first-result
disposition](../../docs/nw06-raster-hierarchy.md#complete-retained-candy-catalog)
Production compilation and native comparison remain open; the structural
shader containers do not predict production DXIL sizes.

The pair raises this draft to 15 source-derived raster intervals of 20.
Five current environment-study intervals, nine later original intervals,
the original score and final audiovisual acceptance remain open.

## Water source schedule

The master loads only the sibling `water.nwgraph`. It descends from the
[Water study](../../references/farbrausch/studies/candytron/water-room/README.md);
that older reference remains outside the delivery and retains its donor cage.
The [original graph](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2510-L2644)
and [dispatch](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4314-L4328)
are from Farbrausch, fr-030 Candytron, adapted under
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).
[Original credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/fr030_final_readme.txt#L24-L32)
include gizmo for the Babe mesh and animation.

The cut uses the first 48 kHz ticks at or beyond beats 216 and 232
on the source clock, `ceil(beat * 20045 * 160 / 147)`. Local ticks
[0,349083) span master [4712621,5061704). The fixed view and moving
parent use the same source clock as the late Spline 63 multiply. The
editable key-7 cage uses the original Water compact occurrence and local
transform, with one subdivision. This replaces the earlier Rotate Josie donor,
not the existing held-pose policy. The fixed Viewport look-at eye is signed
Q16 Z −621057, not the previously double-normalized −155264. The RPT path
normalizes both face positions and the sourced eye exactly once. Original target
Y −41920 and the original eye give the maintained Q16 Euler pitch 4417; zoom,
depth limits and source windows are unchanged. Splines 64 and 65 still drive
rotation and translation; the translation-only parent adds Spline 66 at its
own knots. Label 38 retains the original common motion, not a second camera.
Room geometry and ordered RGB8 post remain unchanged. Skeletal motion, the
deforming Water surface and dynamic lights are still missing. The “030” glyph
is still a procedural approximation. At original key-seven tick 4,865,856
a sparse CPU ray sees the recovered actor at depth 1.509581 before the room
at 18.234985; the old eye missed the actor. This is not a GPU, final-frame or
whole-master acceptance. Earlier whole-master receipts are historical and do
not qualify this changed leaf.
The transport score
retains the first twenty markers and appends cut_20 at tick 4712621.
The linked NWAS digest is
`379ebed05daff4c9987d0a28ac511c538f6d73ed88c760d419d4ad57cf4420c8`.

## Bday room

The shipping child initially matches the [standalone study](../../references/farbrausch/studies/candytron/bday-room/bday.md).
Adapted from [Farbrausch and contributors, Candytron](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2295-L2348)
under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).
The inward box at lines 1877–1892 uses two subdivision levels instead of
three. The halved scene and camera preserve projection. The two passes
reuse the Bunt glyph adaptation. Only one of the three lights is present.

The dispatch at lines 4277–4286 selects [232,245.375). Round each absolute
boundary as ceil(ceil(beat × 20045) × 160 / 147). Water ends at 5061704
and the 291812-tick room ends at 5353516. The 14-beat local clock envelope
does not extend the clip. This marker score does not resolve the original
420 versus 443.375 ending.

The room is static. Spline 39 adds Y scale, while the initial affine
track supports X scale. The key-3 actor, star travel (40), blend (41),
and the sum of rotations 42 and 43 between extrusion stages remain open.
The direct room omits the blur, crash zoom, color merge and white overlay.
No original music, motion parity, visual or physical acceptance is claimed.

## Zusammenbruch room

Adapted from [Farbrausch and contributors, Candytron](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2350-L2408)
under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).
[Source license](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE)
and [original credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/fr030_final_readme.txt#L24-L32).

### Time and source

The [dispatch](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4295-L4301)
selects `zusammenbruch` on [245.375, 248). Convert each boundary independently
as ceil(ceil(beat × 20045) × 160 / 147). At 48 kHz this yields master ticks
[5353516, 5410787) and a 57271-tick child. The three-beat integer envelope
covers that duration. The original player uses `josie_.v2m` at 132 BPM
(lines 4588–4591). The synthetic score appends cut_22 at tick 5353516 and leaves the original ending unresolved.

### Visible layer

- Adapt [walk_scene_room](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1877-L1892)
  through the existing editable 66-point/64-face proxy (1,190 refined vertices,
  6,144 indices) and its two ordered room material passes. The `030` outlines
  remain approximations.
- Link the source Label 3 Spline 48 turn before the original room and common
  parents. Use the fixed source camera and four lamps ordered point,
  directional, directional, point. Camera, room and point lamps receive
  the same origin translation; directions do not. Clip distances use the
  existing hierarchy quarter-scale conversion.
- The room-only output feeds the original direct 9/16-input-texel diamond
  and two pool-texel diamonds (9/8 and 9/4), then subtract tint and additive
  presentation. This is the [isolated source-derived room study](../../references/farbrausch/studies/candytron/zusammenbruch1/README.md)
  linked at the existing source window, not a reconstruction of the complete
  composed image.

### Missing layers

The original animates the Babe mesh (keys 11–15, label 11) through
Spline 47, with a subdivision and `blue_room_babe_mat` before the two
actor parents. The performer is still missing, so the linked post input
is room-only. No image, physical playback or hardware acceptance is claimed.
