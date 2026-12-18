# Selected source route and remaining differences

**Reference:** .kkrieger by .theprodukkt/farbrausch, [fr_public project data
at exact revision](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/kkrieger3383.k),
editable v13 blob `228792226269f92ba4387165b9ada59ef31daeab`. The [data
notice](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/LICENSE)
specifies [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)
for the carrier. Historical code explains scene/multipass semantics; neither
it nor the carrier is executed or shipped. This attribution is not a claim
about a separate retail build, external assets, capture, or source recording.
The Nodewerk work is a new procedural interpretation of a selected source
route, with newly authored geometry, surface fields, cameras and score.

## Source-root scene coverage

The authored cameras select connected environments from source store
`17170 / s.end.stairs01`. Upstream portal bounds are visibility datums, not
drawn walls or dimension authority for the new CSG openings. Bounds below are
represented in this store's source coordinates; the source graph is not a
claim about final placement in every higher-level reference instance.

| Architectural datum | Source geometry / placement | Current evidence and boundary |
|---|---|---|
| Entry: 17164, `sc.en01` ↔ `sc.es01`; center X .5 | Visibility X[−.5,1.5], Y[−1,16], Z[−8,8]; repeated stairs from 17080. | Entry view and stairs only, not a reconstruction of all `sc.en01`. |
| 17160, `sc.es01` ↔ `sc.es02`; center X −15 | Visibility X[−15.5,−14.5], Y[2,19], Z[−8,8]. | Existing passage and landing. Original source width, bend-weight/mesh seams, material atlas and each original step are not verified. |
| 17155 `sc.es02` ↔ `sc.es03`; center X −31 | `17150→17143→17136→17130→17121` positions reusable 17080 at (−32,10,0). Source roof `17078→17062→17057→17040→17033→17020→9368` proceeds through half-pipe/Bend2 and a scaled rotated mesh. | Rebasing, an open elliptical CSG roof and representative ray hits reproduce the useful shape technique, not the vertex/UV map, glazing, or original curvature profile. |
| 17151 `sc.es03` ↔ `sc.es04`, then 17145 ↔ `sc.es05` | Centers X −47 and −63. `17144→17132→17126→17118→17109` places 17080 at (−48,15,0), `17137→17125→17124→17116→17108→17104` at (−64,20,0). Warm point 17117 range 10. | Two entered/photographed modules in the camera route with authored chamber dimensions and stock visual fields. |
| 17138 `sc.es05` ↔ `sc.es06`; center X −79 | Visibility X[−79.5,−78.5], Y[21,38], Z[−8,8]. `17131→17122→17112→17106→17102→17096` places 17080 at (−80,25,0) before its eased bend. Live 17113 point is (−82,32,0), range 20. Unconnected lookalike 17100 is not used. | Local `(x+80,y−25,z)`; center ray clears and side ray hits source-aligned opening. Stock curved vault, independent timber treads, reveal perspective, and source-placed point with independent brightness/fill. |
| 17133 `sc.es06` ↔ `sc.es07`; center X −95.5 | `17170→17168→17167→17165→17162→17158→17147→17139→17133` is a real input chain. Transform 17139 contributes (−95.5,30,0) to local portal X[−.5,.5], Y[−2,15], Z[−8,8]. Portal forwards its **input** 17127, not its linked es06 sector: the source [scene implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genscene.cpp#L1370-L1455) registers the incoming transform and keeps linked sectors as visibility references. | Store-frame bounds X[−96,−95], Y[28,45], Z[−8,8], not a second transform for es06. The independently modeled solid threshold is at local X −15.5. |
| Terminal chamber, `sc.es07` / 17127 | `17127→17123→17114→17107→17103` unites 17097, 17098 and 17099. For 17097, 17087→17089 constructs one slab, 17090 shifts Z+8, 17093 makes its half-turn pair, 17097 shifts X−7.5. For 17098, the `o.r1.end.leddar00` branch shifts X−.5 and uses its half-turn repeat with translation −15. For 17099, the reused `o.r1.wood.roof00` / 17057 shifts X−7.5. The scene and 17115 light inherit 17139. 17115's local (−12,7,1), range 16, becomes (−107.5,37,1) in the store, or (−27.5,12,1) in the authored child. | Center and jamb openings, two separated brick sides, paired stepped fixtures and a roof arch are independently drawable, ray-traced solids. The opposed masonry pair uses the source-derived envelope below. Material, opening sizes and the bright end wall remain authored. The visible closure is a staging choice, not source topology evidence that other routes are closed. |
| `wood.01` side branch, 14790 | The authored carrier connects `sc.en03`, `sc.es07`, and `sc.en03i` through three physically separate input placements under assembly 14827. See the exact transform below. | Three extra views of the transformed side threshold, independently placed fixed door frame, and selected Endlight basin/raised platform motif. Other areas, any branch-select behavior, and original engine/game logic remain outside scope. |

## Side coda source trace and relative placement

The selected [authored carrier](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/kkrieger3383.k)
root `14869 / 101` contains `14868→14860→14853→14837→14827`. Common
ancestor 14853 supplies translation (−292,27.375,220), removed here
because all three inputs below share it:

- **Outer side** `14827→14810→14805→14796→14790→14784`. 14810's
  translation is (0,22.375,164). Portal 14790 has local bounds X[−4,4],
  Y[9,22], Z[−50,−39], giving assembly bounds X[−4,4], Y[31.375,44.375],
  Z[114,125]. The source portal's actual input is sc.en03/14784;
  sc.es07/17127 and sc.en03i/14801 are links, not geometry child inputs.
  Read [the portal handler](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genscene.cpp#L1370-L1455)
  and the source transform stack separately. Delay/activation and visibility
  logic are not reimplemented.
- **Stair branch** `14827→14811→14800→17170`. 14811 uses a quarter turn
  around Y and translation (0,.25,17). The source [Euler transform
  convention](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_types.cpp#L2692-L2737)
  maps stair-store (x,y,z) to assembly (z,y+.25,17−x). Inverse mapping
  of 14790 thus lands at stair-store X[−108,−97], Y[31.125,44.125],
  Z[−4,4]. The new child's published asset space is side-local
  `(x,y−7.5,z+44.5)`. The current gallery terminal camera becomes
  (1.65,.29,.77), with its correctly turned forward vector. That point
  is 1.21 units below the original portal AABB. The camera gains height in the next
  authored motion. The camera path and new solid opening do not imply
  original continuous overlap visibility or historical collision.
- **Interior** `14827→14814→14801→14795`. 14814 places sc.en03i at
  (0,32,132.625), independent of 14810. The extra 14785 branch offset
  (0,1.125,3.5) gives side-local (0,10.75,−27.875), or
  (0,3.25,16.625) in the authored child before modern frame sizing.
  Sibling 14788 links the multi-piece door assembly 14865; the authored
  coda includes a fixed stock frame and leads into the room, not that
  asset's modeled moving door or interaction.
- **Endlight room:** `14784→14775→14767→4436→4435` groups the visible
  selected primitives, three lights, elevation structure and
  `4431 / o.r1.end.brunnen`. Geometry under 4431 has the 4424, 4408,
  and 4409 placements; its other sibling 4434 reaches the 4422 placement
  and geometry via `4412→17825 / o.r1.end.elev01`. The new chamber
  makes an original hollow cylinder-based basin and a separate static
  grated platform. Three live light positions after child rebase:
  4428 (−8.75,4.5,46), 4429 (8,10.5,23.5), 4430 (−9,6.5,52.5)
  with source ranges 28, 20 and 18; brightness and additional fills are
  authored. No representation of trigger/elevator movement or other
  non-geometric behavior. Shaft texture, grated material, well
  proportions, historic post effect and exact canopy are not reproduced.

The new scene deliberately turns the stock brick recipe's first color
and bump axes into local Z for its X-facing walls; ceiling/timber field
uses X/Z. This uses the existing general-purpose signed independent
fields, not a bespoke drawing path or original bitmap compositor.

## Material, light and composition residuals

Source class 0xd0 is the legacy one-material multipass implementation
([material code](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmaterial.cpp#L158-L367)),
not the different NW-42 Material 2.0 stack. The live graph downstream of the
selected `sc.es06` and `sc.es07` parents resolves these six exact stores.
The later Endlight room has additional metal and furnishing source
materials; its generated plank/metal trim and light appearance are
scoped stock substitutes, not a claim of re-created material graphs.
Numbered positions below are legacy graph bitmap slots, not Nodewerk inputs.

| Source material | Live source inputs | Stock representation in this candidate / residual |
|---|---|---|
| 17836 `mat.bricks.big02` (0x20f) | Color 0: 25047 `t.wall.04d`; layered 2: 25085 `flat.bricks.big.bright01`, 3: 17926 `flat.drippings.01c4wood02`; independent lighting bump 4: 25089 `b.bricks.big01`. | `brick` uses independent analytic RGB and signed tangent bump at fixed geometric depth. It does not reconstruct the selected mesh's UVs, per-layer transforms, brick tint/drip multiplication or bitmap bump function. |
| 13595 `mat.wood.00` (0x20f) | Color 0: 25737 `t.wood.drrty01`; bump 4: 13793 `flat.wood.drrty01bmp`. | `vault_wood` is a stock projected field on new stock elliptical solids. No original wood grain, dirt maps, shrinkwrap, mesh directions or filtering/mip equivalence. |
| 25718 `mat.wood.drrty01b0` (0x20f) | Color 0: 25788 `t.wood.drrty01b0`; bump 4: 25775 `b.wood.drrty01b`. | `timber` is independently adjustable RGB/bump on treads/paired fixtures. Exact finish, scale and texel tangent direction are not established. |
| 15844 `mat.wood.00b` (0x20f) | Color 0: 25737; layer 1: 15088 `flat.rect.01`; primary bump 4: 13793. Link 5: 15062 `b.rect.01` resolves, but is not sampled in the observed 0xd0 + 0x20f light/texture paths. | Treat the two distinct live color appearances as authored timber and trim, not a reproduced composite. Do not propose second-bump support based on an unconsumed link. |
| 22353 / 22355 `mat.glow.opaque.01c/.01d` (0x8117) | Environment slot 6: 22351/22352 `t.glow.opaque.01c/.01d`; separate late depth-equal pass under stored flags, not a baked point light. | Emissive porcelain and authored, separately positioned point lights/louvres. No reproduction of the environment-projection texture, late depth-equal combiner or whether a matched view looks identical. |

The source's base/light/shadow/multiplicative-color pass sequence is not
recreated by claiming multiple passes for a stock Common solid. The engine
already shades direct points, occlusion and independent RGB/normal fields on
the actual opaque architecture. 0x20f does **not** set the legacy 0x0400
alpha gate; these wall/wood findings do not establish a need for alpha
coverage, arbitrary texture sampling, additional bump layers, a new runtime
or DXR. Exact layering, environment/glow appearance, historic sampling and
compositing should be compared in representative source/native stills first;
record a concrete requirement and a reduced control before enlarging the
operator contract.

## Reusable editable composition recipes

Use a scratch copy of the complete linked project in Studio. These are
existing generic Common operators, not new engine requirements. The values
below are from the actual editable children; the expected properties
describe what a focused check should distinguish, not new native observations.

| Recipe / child | Editable operator chain and controls | Positive and negative witness |
|---|---|---|
| Open architectural threshold, `passage.nwgraph` | `box_entry_gate_solid` half extents (0.24, 3.2, 6.45); `opening_entry_gate` half extents (0.36, 2.4, 2.4) → `offset_entry_gate` translate (0, −0.65, 0); subtract the latter from the former in `portal_entry_gate`. | At the instance transform, a ray through the aperture clears while a lateral ray hits the jamb. A solid-only control closes the opening; keep the ray, camera and instance placement fixed. Visibility bounds from the source are not this drawable solid. |
| Hollow elliptical rib, `vault.nwgraph` | Scale radius-1 cylinders `rib_master_outer` and `rib_master_inner` by (4.94,1,5.78) and (4.67,1,5.51), respectively; half heights 0.115 and 0.235. Subtract the inner from the outer (`rib_master_hollow`), then intersect with translated `rib_master_top` in `rib_master_sweep`. | Compare the center void, shell and cut side at one instance. Removing the subtraction fills the void; removing the intersection restores the full ring. The wider/longer cutter must pass through the shell, not leave a coincident cap. |
| Independent surface appearance, `wood-side.nwgraph` | In `film.production.solid_surface.materials.brick`, edit `color.high` independently of `bump.height` (0.041). The color axes are (0,0,0.88) and (0,1.32,0); bump axes (0,0,0.91) and (0,1.34,0), keeping fields on the X-facing walls. | Compare color/depth at identical camera, tick and lighting; a color-only edit and bump-to-zero edit should change shaded RGB without changing hit depth. Use a visible brick patch; do not infer a texture/UV reproduction or test a face with collapsed projected coordinates. |
| Open basin and separate grate, `wood-side.nwgraph` | `open_basin` subtracts `raised_void` (cylinder radius 2.52, half height 0.58, Y offset 0.18) from `basin_outer` (radius 3.03, half height 0.48). `platform_grate` repeats a box of half extents (0.05,0.046,1.7), seven copies at X spacing 0.48. | Check rim hit and cavity ray separately from grate hit/gap; preserve the basin and platform instance transforms. A solid-only basin control fills its cavity. A grate is separate stationary geometry, not an animated elevator or historical collision proof. |

For a changed child use the normal linked master Save/Reopen and export path.
Retain the unchanged master timeline and score when the edit is visual only.
Compare like-for-like render extent and camera sample; archive the exact
editable revision, actual source/EXE/NWP identities, and the observed
color/depth or ray result separately. Do not modify the shipping graph merely
to run these controls. The current R4/R5 author receipts are local evidence;
native reference-aligned stills and moving sequences remain outstanding.

Further evidence to converge on production: capture aligned entrance,
high/low stair, transition, terminal roof, fixed frame and basin stills + one moving traverse with
legal reference handling; check proportional discrepancies, brace/roof
shapes, tile scale/dirt, introduced closure tone, contrast and camera
readability rather than treating graph reachability as fidelity. Qualify one
native FHD Common EXE and validate real playback/video and sound. No score
impersonation, added CI lane, or claimed visual/RTX result.

## R8 material projection repair — stock route, not fidelity approval

The R7 native FHD playback completed all 13 cues without audio underruns
or clock discontinuities, but the owner rejected the visual appearance
([observation](https://github.com/Bateriusz/nodewerk/pull/120#issuecomment-7474939760)).
The first four children's broad side brick faces are Z-normal and their
local X/Y mapping is correct; Wood-side's X-normal side walls correctly
use Z/Y. A blanket axis swap would therefore break working surfaces.

Three transverse walls and eighteen timber braces used inappropriate
local material axes. For the unrotated thin X-normal
`es07_closing_wall`, bind an otherwise identical `brick_zy` with Z/Y
color and bump axes. For the unrotated thin Z-normal `closed_backing`
and `endlight_rear`, bind `brick_xy` with X/Y axes. The nine pairs of
rotated timber braces in Wood-side have a thin local X extent; bind
`timber_yz` so the long local Y and cross-section Z face coordinates
both contribute. Keep the original material rows, frequencies, phases,
colors, bump heights and treads; only clone/rebind the required rows.
No geometry, lights, camera, cut, master or score changes.

Focused CPU material-response witness against main `fb9e8f07c4e299de45bf0259bc9eddcce632d3fc`:
copied exact `film_solid_surface.py` ranges 1–29, 53–88, 142–189
(3967 ASCII bytes, FNV-1a 6b1d1d19), with the stock binary32 helper;
the unused transform-cache import was stubbed. At the positive thin-axis
face, local Y=.1, 257 evenly spaced samples across the full horizontal
extent, use the authored rigid translations and `material_point` /
`response`. The unmodified configurations had zero horizontal red
span and zero horizontal shading-normal component span; corrected
ranges are:

| Face | Red span (linear) | Horizontal shading-normal span |
|---|---:|---:|
| es07_closing_wall | 0.198357 | 0.224753 |
| closed_backing | 0.198334 | 0.224750 |
| endlight_rear | 0.198357 | 0.224748 |

For the first left/right rotated brace pair (+/-36 degrees), sample
257 points along local Y on X=.116, Z=.1 with the rigid inverse and
world normal/tangent. Old red span < 5e-8, lengthwise shading-normal
span < 1e-14; corrected red span approximately .0995312 and
lengthwise normal component span .107327. This is a reduced exact
stock-function coordinate/response check, not full graph admission,
wire precision certification, shader execution, ray sampling or a
reference-aligned image. Existing Common export and independent shader
proof must qualify the exact new graph revision.

### Remaining first material slice

The pinned source material class 0xd0 uses independent texture slots and
a post-light combiner, with a separate bump input; the stock v1 field
computes one separable periodic pulse weight and one RGB endpoint
interpolation plus an independent single bump. Even with correct axes,
all its RGB colors lie on a single line segment. As a neutral capability
discriminator (not source pixels), take base RGB (.8,.5,.3), independent
multipliers (1,.5,1) and (.5,1,.5). The base and separately modulated
colors have nonzero cross product (.0375,0,-.1); no two-endpoint RGB
interpolation can reproduce these three colors. The v1 schema also
has no independent color-layer fields. Thus do not mistake the axis
repair for restored brick courses, independent dirt/drip layers or
wood grain. NW-41 already established that the typed NW06 raster texture
edge cannot connect directly to an ordinary film shader. The next
source-aligned reduced brick/wood/light witness and shared material
design are separate High work; coordinate with #127 rather than
forking the film surface path. The full reference material/lighting
comparison and new native visual acceptance remain outstanding.

## R9 north-wall product slice

The first v2 product receiver is the inward +Z face of
`north_terminal_masonry` in the actual `end-gallery.nwgraph`. This follows
the [accepted R3 binding and coordinate plan](https://github.com/Bateriusz/nodewerk/issues/133#issuecomment-7482413702)
and the [adopted conditional material/effects contract](https://github.com/Bateriusz/nodewerk/issues/133#issuecomment-7578852076).
The qualified implementation is [#140](https://github.com/Bateriusz/nodewerk/pull/140),
integrated at `7577edffcc455b11826f9ccaf5b4a344cf113f13`.

Clone ordinary `brick` as `brick_terminal_north`, including its base color,
emission, roughness, specular and the existing prelight color and signed
bump fields. Only `north_terminal_masonry` binds the clone. The seven
remaining brick receivers retain their existing slot and recipe. All 200
objects, six point lights, transforms, camera tracks, action/presentation
clocks, bloom and tone settings stay as authored in R8. All other children,
the 13-window master and the original procedural score are unchanged.

The R9 shading-only postlight recipe was independently editable:

| Field | Authored controls |
|---|---|
| Ground | RGB (0.5, 0.5, 0.5) |
| Staggered course | U (-0.88, 0, 0), V (0, -1.32, 0), phase (0, 0); low (0.25, 0.25, 0.25), high (0.5, 0.4, 0.3) |
| Wash | U (-0.21, 0, 0), V (0, -0.12, 0), phase (0, 0); low (0.5, 0.5, 0.5), high (0.25, 0.5, 0.5) |

The signs follow the selected source face orientation. The phase origin
and analytic colors are deliberate authored approximations; they are not
recovered UV coordinates or original bitmap pixels. This is ordinary
per-material binding, not a new per-face material system. The slab's caps,
its opposite face and other source receivers are not qualified by this
first inward-face comparison.

The R9 product child was semantically the qualified real-room fixture from
#140, with the explicit default settings written by normal Studio Save.
It was changed and reopened through `GraphEditorSession`, with the same
semantic digest across Save/Reopen, and passed ordinary portable film
admission. The R9 neutral image comparator preserves this clone and its
prelight/bump, disabling only postlight. Independently edit course, wash
and bump controls; compare selected raw color and unchanged hit/depth
against all seven prior brick peers before spatial bloom. Keep the actual
bloom and tone chain for product previews and motion.

The first [product image comparison](evidence/north-wall-cpu-r9.png) and
[sampled authored traverse](evidence/gallery-traverse-cpu-r9.gif) now use
the actual room, lamps, bloom and tone through the unchanged CPU renderer.
They compare the matched v1 control and R9 at reduced diagnostic extents;
the shipping sources retain FHD and their original cameras. The
[exact receipt](evidence/north-wall-cpu-r9.json) records all three constant
diagnostic cameras, eight original-camera samples, unchanged depth in
every pair, and all seven old brick peers unchanged before bloom. It also
records ordinary whole-film Linux diagnostic export: 13 clips, 40 shader
slots, and unchanged score/resources. The nine gallery shader roles are
the only linked HLSL changes against the matched v1 control.

The comparison exposes a remaining visible mismatch: broad soft periodic
spots, without recognizable narrow mortar or source surface wear. The
authored roof traverse provides limited coverage of this wall. Neither
the nonzero RGB delta nor source reachability is fidelity approval. Inspect
the authentic material/bitmap recipe and try the smallest existing-field
parameter correction before proposing another shared capability or
applying the recipe to other children.

Exact current Windows export and owner visual disposition remain distinct
evidence. The earlier owner rejection still applies to the complete
cinematic. The previous synthetic
DeviceRemoved51 and unqualified synthetic depth/re-entry claim retain
their historical scope under the [adopted claim split](https://github.com/Bateriusz/nodewerk/issues/133#issuecomment-7579348303).
The CPU receipt is not native execution, a real-time motion capture or
physical RTX qualification. It does not replace the required aligned
product comparison and owner acceptance.

## R10 single intermediate course trial

The R9 images led to one bounded intermediate trial using existing legal
material parameters. With constant prelight, zero bump and unit wash/ground,
course low zero produced recognizable blocks with very wide dark joints;
low 0.24 narrowed the edge at only four percent factor contrast. R10 uses
low 0.12, high unit RGB, the same isolation settings and the unchanged
course axes/phases/stagger. The
[four actual-room comparisons](evidence/north-wall-cpu-r10.png) show useful
course readability at near, far and grazing views and on the existing
camera track. This supported saving the candidate on the single north
receiver; it did not establish source fidelity or approve other scenes.

The selected prelight endpoints are both RGB (0.3, 0.1865, 0.1255), so their
old periodic spots are neutral. Bump height is zero, deliberately removing
the mismatched broad pulse relief. Both wash endpoints and ground are
unit RGB, leaving wash spatially constant. Their original coordinates and
phases remain stored and independently editable. Compared to the isolated
low-zero and low-0.24 experiments, only course low changes. Compared to R9,
all these neutralizations change, as recorded in the
[current receipt](evidence/north-wall-cpu-r10.json). Ordinary material
color/emission/roughness/specular and the complete scene remain unchanged.
All seven other brick peers have identical raw RGB and hit records.

The authentic material still supplies the shape target. In the pinned
carrier, `17836 / mat.bricks.big02` reaches
`24853 Flat -> 24857 GlowRectOld -> 24864 TransformMul -> 24876 TransformMul`
through `24885 / flat.bricks.big01` and the live 25085 color branch.
GlowRectOld 24857 has center (0.5, 0.5), flat half-size approximately
(0.225, 0.143), falloff radii (0.025, 0.025), power 0.25 and mode 1.
Its [shape implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genbitmap.cpp#L944-L1035)
separates a flat rectangle from its rounded edge. The two
[TransformMul operations](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genbitmap.cpp#L1806-L1888)
use linear additive wrapped copies: one sample-coordinate step (0.5, 0),
then two approximately (-0.3375, -0.334). These source shapes and offsets
are not reconstructed by the fixed quartic pulse and half-row stagger.
The source also mixes independent bitmap dirt/noise and derives lighting
normals through 25084 from a separate height branch. R10 does not recreate
those operations, source palette, bitmap filtering or mesh UVs.

The current candidate has broad rounded joints and a flat, clean surface.
Its readability improvement is a local authoring result; the complete
cinematic retains the owner's visual rejection. No engine operator or new
dependency was required for this step. Current exact-source Windows
delivery, native still/motion comparison, filtering adequacy and owner
acceptance remain open. The R9 motion receipt is historical and cannot
qualify this new source. If further authoring cannot give an acceptable
edge/relief, design a bounded flat-extent/edge-radius field against this
same wall before implementing a shared capability.

## R11 source-shaped rounded rectangle array

The bounded R10 trial exposed a precise missing control: independent flat
extent and edge falloff. The [approved R2 design](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7583399691)
adds that reusable course pattern to the existing `solid_surface` binding.
It is applied to the same actual north wall, with ground .25 to avoid the
unit-ground composition saturating away most of the joint. The
[four actual views](evidence/north-wall-cpu-r11.png) compare the combined
shape/ground edit with R10. Near/grazing show rectangular faces and narrower
mortar. Far/authored views at 160x90 under-resolve the thin horizontal joints
and show dotted vertical marks. Distant filtering and moving stability are
unqualified; no source wear or normal-map relief is present.

The source is Farbrausch `fr_public` commit
`8c8f82c2ae01133370e649bbc05916e7aceecadd`, carrier
`werkkzeug3/data/kkrieger3383.k`, blob
`228792226269f92ba4387165b9ada59ef31daeab`, SHA-256
`85be9d4da4a14be8090cc21d23a220ad81dbde218eaaf52c47ba0491d0ee71fb`.
Material 17836's live 25085 color branch reaches GlowRectOld 24857 and
TransformMul 24864/24876 through the ancestry recorded for R10 above.

| Source control | Saved R11 adaptation |
|---|---|
| GlowRectOld flat half-size | (0.22499997913837433, 0.14300000667572021) |
| GlowRectOld radius 0.024999991059303284 | Explicit binary32 inverse edge (40.00001525878906, 40.00001525878906) |
| TransformMul 24864, one additional horizontal copy | Two columns, step (0.5, 0) |
| TransformMul 24876, two additional copies | Three rows, step (-0.3374999761581421, -0.33399999141693115) |
| Local field placement | R10 axes (-0.88, 0, 0) / (0, -1.32, 0), phase (0, 0) |
| Product color isolation | Ground .25, R10 course low .12/high 1, unit wash, zero bump |

The patch is a flat rectangle plus clamped elliptical falloff. Columns and
rows accumulate in source order with saturation. Derived offsets use exact
rational indexed modulo and one binary32 rounding; this modern analytic
canonicalization is explicit. It does not reproduce the source bitmap's
iterative wrapped bilinear resampling, original C0 intensity, quantization,
mesh UVs, noise/dirt, other color-chain operations or Normals 25084. Existing
source material metadata and the untouched recipes remain editable.

Only the selected postlight recipe and `solid_surface.version` change from
R10. The full scene/NFS1 bytes, other production fields, all eight inspected
hit records and seven peer RGB records are identical. The CPU depth arrays
are identical at all four recorded cameras/ticks. The image pipeline retains
the actual radius-one bloom and tone stage; PNG encoding only clamps and
quantizes their output and applies no additional tone curve. The
[receipt](evidence/north-wall-cpu-r11.json) records the source identities and
comparators. The R9 motion and R10 stills retain their historical source scope.

The actual compiler reports selected factor bounds of approximately
0.021681667121 (Common) and 0.015107442652 (CPU). These are separate outward
bounds against each consumer's selected ray, not CPU/native pixel tolerances.
The new pattern uses the specifically adopted finite-reported-bound rule;
all legacy quartic rows keep their 1/255 cutoff, including in mixed version 3
documents. Phase error below 1/256, finite arithmetic and complete conditional
direct-light/post-effect proofs remain required. The six patches and three
rows reserve 212 additional work units per selected hit. The ordinary
compiler exposes exact fractions and full work/byte accounting.

Actual pinned Linux DXC compilation and whole-film FHD package export are
author evidence. They are separate from the required stock-reader native
swatch/room observations, exact-source CI and two independent final reviews.
Those qualification gates remain open at this checkpoint, along with full
reference-aligned motion, original material detail and owner acceptance.

## North-wall course placement

The [registration design](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7676306395)
changes only the axes and phase of the existing rounded course. The R11
images, error bounds and isolated-wall records above describe their original
source. The carrier and attribution at the top of this map still apply.

In the terminal chamber chain, 17087 is a 16 × 16 × 0.25 cube translated
by (0, −2, 0.25). Its flags 15 select faceted, wrapped, bottom-origin and
scale-adjusted UVs. On the negative-Z face the
[cube mapping](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3112-L3249)
uses positive X and negative Y. Wrap adds the 0.25 thickness to U.
For post-cube coordinates (x,y) that gives UV0 = (x + 8.25, 14 − y).
17088 links material 17836. [TransEx 17089](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3543-L3565)
scales channel 5 (UV0) into itself by 0.75. After 17090 shifts Z by 8,
[Multiply 17093](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4091-L4140)
turns the second copy halfway around Y without a UV offset. With 17097,
17139 and the child rebase, its inward face has X = −23 − x and Y = 5 + y.

Material 17836 selects wrapped UV0 with flags 0x1002 and scale 0.5
for the layer 25085 and for the independent lighting texture 25089.
See [legacy Material11 flags](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/materials/material11.hpp#L85-L102),
[light and postlight bindings](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmaterial.cpp#L276-L337)
and [UV scaling](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/materials/material11.vsh#L181-L195).
The nominal projected coordinates in child space are

- U = 0.375 × (8.25 − (X + 23))
- V = 0.375 × (19 − Y)

At the earlier authored center (−23, 5.73, −8) these gave (3.09375, 4.97625).
Removing whole periods gives phase (0.09375, 0.97625) with local axes
(−0.375, 0, 0) and (0, −0.375, 0). The earlier axes were (−0.88, 0, 0)
and (0, −1.32, 0) with zero phase. The earlier registration used the overlap X [−31, −15], Y [3, 11.85]
on the prior inward plane at Z −7.76. Side-face mapping, bitmap filtering,
dirt and lighting normals remain open.

## Terminal masonry envelope

The existing box `box_north_terminal_masonry` represents both `sc.es07`
masonry slabs. Cube 17087 supplies the bottom-origin dimensions. The local
translation, half-turn repeat and final mesh/scene placements yield the
nominal inward Z planes at −8.125 and +8.125 in the authored child frame.
The common box uses half extents (8, 8, 0.125) at centers (−23, 11, ±8.25).
It spans X [−31, −15] and Y [3, 19], with authored scene Y maximum 19.
The source trace above establishes the box envelope. Original mesh faces,
vertex color, wood fixtures, vault and historic material passes remain
separate source work.

At the new north center the same formula gives unwrapped course coordinates
(3.09375, 3). Local phase (0.09375, 0) preserves the registered world-space
course. The south slab keeps its existing `brick` recipe. The geometry
update changes hits on the two slabs without moving any other authored
object, camera, cut or light. [Scoped source intake](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7695054123)

In the slab-only increment's fixed FHD CPU comparison, 14 rays that
previously hit below Y 3 reached the background. Those rays clear the
source slab envelope.

## North-wall relief adaptation

The selected `brick_terminal_north` material uses rounded-course relief v4
with height 0.45, flat half-widths (0, 0), inverse edges (3, 5), and relative
phase (0, 0.03125). The profile is an editable adaptation of the observed
registered V-mortar response. Its phase is independent of the source-derived
course placement above. On the current north slab, keep the course phase
(0.09375, 0), lighting and geometry unchanged. This increment addresses local shading relief.
Original height-chain reconstruction, historical bitmap filtering, RGB
fidelity and physical acceptance remain open.

## Terminal timber supports

The drawable fixture branch `17098 → 17095 → 17009 → 17003 → 16980`
includes Cube `16952` through the `o.r1.wood.side01` and
`o.r1.wood.block02` stores. It is a bottom-origin closed box of nominal
dimensions (2, 4, 1). The selected path uses the 16948 offset, 16980 Z
scale and placement, 16997 Z offset, 17003 repeat and 17098 translated
half-turn pair under scene transform 17139. The UV transforms 16956 and
16971, and the collision data, contribute no drawable positions. Use the
existing `box_es07_timber_support` node with half extents (1, 2, 3) and
four placements in source order. The two repeated placements retain a
180-degree Y rotation. [Scoped source intake](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7697260293)

| Support | Child X range | Child Z range |
|---|---|---|
| 0 | [−23.0009996891, −21.0009996891] | [3, 9] |
| 1 | [−23.0009996891, −21.0009996891] | [−8.875, −2.875] |
| 2 | [−24.9990003109, −22.9990003109] | [−9, −3] |
| 3 | [−24.9990003109, −22.9990003109] | [2.875, 8.875] |

All span Y [2.5, 6.5]. The existing analytic `timber` material represents
the source `mat.wood.00` wood without claiming its original color, UV or
bump response. The source's ShadowEnable(0) excludes this family from
shadow volumes while preserving ordinary material rendering. The four
editable instances join `outer_es07_shell` in the existing point-shadow
exclusion. Each remains visible to primary rays. The six lights and the
previous 200 object definitions remain as authored.

The roof and es06 drawable bounds miss the fourteen previously exposed
below-slab rays. In the four-support increment, eight of those rays
reached the supports and six reached the background. In its full-room
FHD CPU comparison, the supports became the first owner on 58 of 385
rays. All 941 eligible point-light checks retained their prior shadow
owner at the former receiver positions.

### Complete terminal timber assembly

The complete 36-piece drawable family follows
`17006 → 17003 → 16997 → 16991 → {16980,16981}` and the rotated pair
at 17098. It retains the four earlier supports and adds the 32 remaining
members in source order. The three closed source boxes derive from Cubes
15889, 15901 and 16952. The 15889 box carries the 15935 mode-2 shear
`y′ = y + 1 − 0.5x` before the assembly placements. The stock graph
factors the centered planar map into two Z rotations and a positive
scale. Its containing intersection constrains the stock bounds. The
constraint has no independent drawable instance. Deep companions use
the source Z scale, and the mirrored placements retain the half-turn.
[Scoped source design](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7699082981)

The source assigns `mat.wood.00` to 20 members and `mat.wood.drrty01b0`
to 16. The project uses the existing analytic `timber` material for
all 36. They remain primary-visible and join the existing point-shadow
exclusion under the source shadow policy. The 204 prior object rows,
nine materials, six lights, camera and clock windows, other children,
master cuts and score stay as authored. Ordinary and portable admission
both report 377,502 work units and 51,180 scene-table bytes. The shared
cap faces remain at Z ±9 after portable packing.

The 385-ray FHD CPU comparison against the four-support increment
retains 314 first owners and depths, adds six timber hits to former
background rays and replaces 65 previous hits. Of those replacements,
63 have a nominal nearer timber surface, one lies in a stock field
epsilon around a timber edge, and one changes depth order within that
epsilon. Four of the eight previous support witnesses retain their
first owner. Nearer companion timber covers the other four. All 1,008
eligible point-light checks from the preceding room and all 941 from
the earlier slab room retain their shadow owner or miss at the sampled
receivers. A caster-enabled counterfactual confirms the new geometry
can block the tested light rays when included.

The ordinary FHD master export includes all 13 cues and the same
2,976,000-tick score. The three linked gallery windows share the
qualified gallery program. The 60-piece timber sibling remained outside
that earlier increment. Terminal luminaires and vault, adjacent es06 work,
original UV and texture response, whole-scene appearance and native playback
remain open.

## Lower terminal timber and preview handoff

The 36-member lower body follows `16996 → 16990 → 17002 → 17005 → 17007 →
17008 → 17009 → 17091 → 17095 → 17098`. Its nominal gallery bounds are
X [−31, −15], Y [2, 8.5] and Z [−3.75, 3.75]. Five editable shape recipes
cover the body. The lower 15889 shear uses the existing centered timber
recipe with its depth scaled by 1.5. The subdivided 15907 treads have
affine faces and use a closed box. The remaining boxes come from 16952,
15901 and 16958. Independent instances retain the source order, offsets
and half-turns in both placements. [Approved source design](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7701013875)

Six members use source `mat.wood.00` and 30 use `mat.wood.drrty01b0`.
All use the gallery's analytic `timber` surrogate and stay visible to
primary rays. The source disables volume shadows for the whole lower body.
Its 36 instance IDs join the existing point-shadow exclusion. Exact source
UV and texture response remain open. The next section maps upper branch
16999 and tapered branch 16998.

The original gameplay viewport takes the eye from the player-driven
GameCam. The new choreography adjusts the authored eye and target by the
same translation at each affected control. [Player camera](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kkriegergame.cpp#L1744-L1762) · [Viewport selection](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1008-L1094)

| Child and local tick | Eye and target translation |
|---|---|
| End gallery 586000 | (0, −0.30, −0.05) |
| End gallery 624000 | (0, −0.125, 0) |
| Wood side 0 and first-shot defaults | (0, −0.125, 0) |

At the hard cut at master tick 2256000, the gallery terminal control maps
into the incoming side control by `(X,Y,Z) → (Z,Y−4.625,−22.5−X)`.
Gallery local tick 623999 is the last selected pose. The outgoing and
incoming lenses differ and keep their original clipping distances. The
eye-path clearance concerns the new lower body. Near-plane coverage uses
finite camera samples. Continuous frustum clearance, gameplay collision
and historical rendering require separate evidence.

## Upper and tapered terminal timber

The upper `16999 → 16993` and tapered `16998 → 16992 → 16982` branches
are the two remaining siblings of the lower body under 17002. Each
contributes six members to each placement at 17098. Their combined
nominal bounds in gallery space are X [−31, −15], Y [11.75, 25.21875]
and Z [−4.21875, 4.21875]. Each branch contributes four source
`mat.wood.00` and eight `mat.wood.drrty01b0` members. All use the gallery's
analytic timber material. [Approved source design](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7705548834)

The upper branch reuses the three stock lower profiles. The bypassed
16999 shadow operation leaves the upper 12 members eligible as point
casters. The active 16998 operation disables volume shadows, represented
by the existing point-shadow exclusion for all 12 tapered instances.
Both families stay visible to primary rays. [Source shadow operation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L5015-L5024)

The mode-2 operation 16982 scales Z by `1 − 0.875t` across pre-taper
Y [−0.5, 6.8125]. The six resulting source faces of each member are
planar, including the subdivided shear faces. The 16967 Z repeat comes
before tapering and gives the two sides distinct profiles. Six editable
stock recipes use a containing box and rotated finite box constraints
whose side and back caps sit beyond that box. The second 17098 placement
uses the original half-turn. The authored gallery maximum Y is 25.3125,
including space for the stock packed bounds. [Source taper operation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4175-L4244)

The current gallery and rebased wood-side eye paths and near rectangles
stay below the upper and tapered members. The original lights, inherited
masks and visibility logic still require historical comparison.

## Shared terminal closure in the side child

The side child uses the established `(X,Y,Z) → (Z,Y−4.625,−22.5−X)` chart
for the gallery's 96 source-derived timber owners and two terminal masonry
slabs. The transfer retains the gallery's instance order and reuses the
editable local shape recipes and independent transforms. The 84 excluded
timbers remain primary surfaces. The 12 upper timbers and two masonry slabs
participate in point-light occlusion. The existing seven side lights keep
their authored positions, colors and other controls.

The two slab materials retain their respective gallery local coordinates.
`brick_terminal_north` carries the version 3 rounded-rectangle course.
`brick_terminal_south` uses the ordinary gallery brick recipe under a
separate side material ID, so the existing side `brick` receivers retain
their previous color and bump projections.

The former first side rail crosses lower timbers 35 and 33 at local ticks
7,631–48,759 and 80,487–90,311 respectively, rounded outward. The revised
authored rail keeps the cut pose, the tick 228000 exit pose and both lenses.
It follows a shallow path until Z 8.7 and rises after the source treads.
The two `side_ascent_tread` and `side_ascent_edge` pairs 06 and 07 move
down by 0.07 and 0.23 units respectively. The later side shots and the
2,976,000-tick master and score retain their existing timing.

The placement and finite geometry are source-derived. The camera and the
four step and edge adjustments are editorial. Probes of the nominal lamp
bodies in the revised first view met the shared closure before reaching a
lamp. The original glow material and fixture visibility, adjacent es06
geometry, timber appearance and full playback remain open.
[Approved source design](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7713197501)


## Terminal vault in the gallery

The terminal path `17099 → 17094 → 17057` supplies nine drawable source
owners. The gallery represents their finite outer forms as 34 editable
stock CSG cells in the established `(-15.5,+5,0)` gallery coordinates.
The original editable project reference and CC BY 3.0 attribution appear
at the top of this map. The changed form is a Nodewerk solid representation
with the existing authored `vault_wood` surface field and film camera.
[Approved High design](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7715629266)

| Source primitive | Owner ordinals | Stock cells |
|---|---|---|
| 15852 through Mesh_Bend 15928 | 01, 02, 05, 06 | Three affine cells per plate. Each middle cell spans two coplanar lattice strips. |
| 15875 through Mesh_Bend 15973 | 00, 04 | Six finite affine cells per plate. |
| 9323 through Mesh_Bend2 9338 | 08 | Eight annular chord cells with finite axial ends and an open inner span. |
| 17014 | 03, 07 | One rigid box per post. |

The `terminal_vault_owner_XX_cell_YY` IDs keep instance order and the
logical owner relationship. The 25 internal interfaces share opposing
canonical planes. The stock box constraints give finite selected
`convex_fields` version 1 boundaries. Four sources contribute the three
mode-3 spans, and two contribute the six mode-7 spans. The halfpipe uses
its finite chord stations. Gallery scene Z bounds reach ±9.6, covering
nominal vault span ±9.5625 and the measured outward swept candidate
extent ±9.58620625.

Six source owners use `mat.wood.00b` and three use `mat.wood.00`. Both are
represented by the authored analytic material. ShadowEnable 17053 disables
source volume shadows. All 34 gallery cell IDs participate in primary
rays and join the existing point-shadow exclusion. The established
96 timber owners, masonry slabs, old staging surfaces and six lights
retain their scene roles.

The full gallery and side camera screens found no first-hit vault surface
on the bounded held-shot samples. The separate [editable inspection pose](README.md#inspect-the-terminal-vault)
looks above those occluders. It keeps all gallery objects, materials and
lights. The master keeps its camera rails, ship lenses, cuts, other child
sources, and 2,976,000-tick score. The adjacent timber increment below
extends source root `17112`; the architectural increment below also receives
its roof, masonry, fixtures and cylinder caps. Nonplanar lamp bodies,
original UV, bitmap and bump behavior, collision and historical GameCam
remain independent work.

## Adjacent es06 timber

The gallery now represents the complete timber family under source mesh
root `17112` (`sc.es06`). The original editable project and CC BY 3.0
attribution at the top of this map apply to this changed solid
representation. The root follows `17112 ← 17106 ← Mesh_Bend 17102 ←
placement 17096 ← 17092`, including both copies of the 17077 assembly.
The chart from the evaluated source vertices to gallery coordinates is
`(X,Y,Z) → (X+80,Y−25,Z)`.

| Source primitive | Source owners | Editable stock cells |
|---|---:|---:|
| 16952 | 24 | 24 |
| 15901 | 24 | 24 |
| 15907 | 22 | 22 |
| 16958 | 2 | 2 |
| 15889 | 24 | 72 |
| Total | 96 | 144 |

The `es06_source_owner_XXX_cell_YY` names preserve the drawable ordinal
within source root 17112 and the finite strip within that owner. The
outer Bend has fixed interval [-1,95], its authored axis and mode-5
quartic weight `16 t²(1−t)²`. It acts on the source vertex lattice before
the finite faces are constructed. Each 15889 profile uses its four
original X stations and three six-plane cells. The profile's whole
surface is nonconvex; a single enclosing hull would change its shape.
The 48 internal interfaces use a shared dyadic coordinate vocabulary.
The other 72 bodies have one six-plane boundary each. Existing boxes,
translates, axis rotations and intersections supply the finite stock
composition selected through `convex_fields` version 1.

The 22 source tread bodies replace all 23 `es06_tread_XX` staging
instances and their 23 `es06_edge_XX` strips. Their two exclusive box
recipes and library links retire with them. The other 284 gallery objects
remained at this timber increment, including the terminal timber, shared
masonry closure and all 34 terminal vault cells. That increment produced
428 objects with the same six lights; the architectural adoption below
produced 550 objects before the later lamp increment.

Source material families `mat.wood.00` and `mat.wood.drrty01b0` use the
existing authored analytic `timber` field. Source shadow policy has
84 noncasting and 12 casting logical owners. After finite decomposition,
124 cell IDs join the existing point-shadow exclusion and 20 remain
eligible. Every cell still participates in primary rays. The original
UV coordinates, bitmap layers and bump appearance are not represented
by that material substitution.

Source owner 97 occupies the former camera boundary at gallery tick
416000. Both adjoining shots now use eye `(-13.9,1.9,0.51)` and target
`(-20.32,3.2,0.67)` at that shared key, a paired Y shift of −1.15.
The direction at the key is preserved. Other keys, lenses, the first
and last gallery poses, the three master references, gallery-to-side
cut at 2256000, peer child sources and score are unchanged. This is the
authored cinematic camera, not a reconstruction of historical GameCam.

The original root has 175 drawable owners. This timber increment covers its
complete 96-owner timber family. The architectural increment below adds
15 owners and the later lamp increment adds the remaining 64. The source-derived numeric model
evaluates original finite vertices; it does not claim retail x87 or
historical GPU bit identity. [Approved source design and implementation
scope](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7719700153).

The timber increment selected a 16,777,216-unit geometry work budget for
the complete host arithmetic proof. Its measured candidate required
9,430,438 directed units; the ordinary geometry DAG has 1,702 evaluation
units. Aggregate proof storage uses the bounded host policy described in
[selected convex fields](../../docs/convex-fields.md). Runtime pixel work,
scene/blob sizes and package allocation retain their existing limits.
[Approved host-proof budget adjustment](https://github.com/Bateriusz/nodewerk/pull/279#issuecomment-7720030931).

## Adjacent es06 architecture

The gallery adopts the complete 15-owner architectural family at drawable
ordinals 160–174 under source root `17112`. The source carrier, pin and
CC BY 3.0 attribution at the top of this map apply. The path and coordinate
chart are the same as the adjacent timber: `17112 ← 17106 ← Mesh_Bend 17102
← placement 17096 ← 17092`, including the two 17077 copies, followed by
`(X,Y,Z) → (X+80,Y−25,Z)`. The fixed-interval quartic Bend acts on the original
finite source vertices before the stock boundaries are constructed.
[Approved source design and implementation scope](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7721494015).

| Source family | Owner ordinals | Owners | Editable stock cells |
|---|---|---:|---:|
| 15852 roof plates | 161, 162, 165, 166 | 4 | 16 |
| 15875 roof plates | 160, 164 | 2 | 12 |
| 17014 posts | 163, 167 | 2 | 2 |
| 9323 roof halfpipe | 168 | 1 | 64 |
| 17037 masonry | 169, 170 | 2 | 8 |
| 17027 circular fixtures | 171, 173 | 2 | 32 |
| 17039 octagonal caps | 172, 174 | 2 | 2 |
| Total | 160–174 | 15 | 136 |

The `es06_source_owner_XXX_cell_YY` IDs retain the source drawable ordinal
and finite cell. All original X stations remain. Masonry's coplanar Y
subdivisions coalesce; the halfpipe retains the original 1×8×8 lattice.
Each circular fixture retains 16 finite strips, including the coincident
end interface. Each Cylinder source has 18 vertices, including both cap
centers. Its ordered cap fans remain in constant-Z planes after the full
source chain, so one ten-plane convex body represents each octagonal cap.
Existing boxes, translates, axis rotations and intersections supply these
finite boundaries through selected `convex_fields` version 1.

The source receipt contains all 592 ordered faces of these 15 owners.
Their original first-corner fans produce 1,152 source triangles in total,
including eight on coincident fixture interfaces. These are distinct from
the 824 stock cell facets: 480 exterior facets and 172 opposing interface
pairs. Independent source-bound reception checked winding, area, finite
face support and the source cap centers. The canonical interface pairs use
the existing shared dyadic vocabulary. Source geometry equivalence is at
the declared finite numeric boundary, not historical x87 or GPU bit parity.

All relevant MatLink operations select all source faces at pass 0. UV-only
masks do not delete position faces; the admitted Cube flags add no
collision-only replacement, and Cylinder mode 0 retains both caps. Every
new owner is a noncaster under its actual ShadowEnable ancestry. All 136
IDs join the existing point-shadow exclusion. They retain ordinary primary
and applicable secondary-ray participation; exclusion does not make an
internal interface invisible to those rays.

| Source material | Existing gallery material | Remaining appearance work |
|---|---|---|
| `mat.wood.00`, `mat.wood.00b` | `vault_wood` | Original UV, bitmap and bump composition |
| `mat.bricks.big02` | `brick` | Original UV course and layered bitmap functions |
| `mat.glow.opaque.01c` | `porcelain` | Original environment and depth-equal material pass |

The source flags are `0x20f` for wood/masonry and `0x8117` for opaque glow;
the `0x0400` alpha gate is absent. Material shadow-pass availability and
per-face ShadowEnable are separate source controls. The material mapping
preserves the source assignment but retains the existing authored analytic
appearance. Source normal interpolation, vertex colors and late material
passes are outside this geometry increment.

The 14 retired instances are `outer_es06_shell`, `gallery_rib_00` through
`gallery_rib_06`, `north_stair_wall_1`, `south_stair_wall_1`, and north/south
`walk_banding_1` and `walk_banding_2`. Their exclusive shell and wall recipes
and two library links retire. Shared rib and banding recipes remain for
the other consumers. All 414 other objects, existing camera keys and lenses,
six lights, scene bounds, 624,000-tick gallery duration, three master windows,
gallery-to-side cut at 2,256,000, peer sources and score are unchanged.
This architectural increment produced 550 objects and 314 selected convex roots.

The graph declares 33,554,432 units through the existing authored geometry
budget. The actual ordinary full-gallery proof uses 23,749,894 units and
51,191,909 charged peak bytes, below the unchanged 67,108,864-byte host
ceiling. Runtime work is 2,810,296 of the unchanged 4,194,304-unit limit;
the packed scene is 124,224 bytes. Global defaults, scene/blob policy and
player resource limits are unchanged. This authored work envelope is
separate from the proof of finite geometry equivalence.

The ordinary candidate receipt checks all 824 cell-face controls, 272 finite
misses and 172 interfaces. The maximum measured controlled depth error is
2.400e−6 and minimum controlled normal dot is 0.999999905. All ten current
camera path segments remain outside the new cell union, with a packed
near-sphere clearance of at least 5.721815. This domain result applies to
the current authored camera; it does not qualify every edited camera or ray.
A bounded 382-ray sample at four held ticks finds eight new-source first
hits at tick 130000, covering the halfpipe, both roof-plate families and
masonry. The other sampled ticks have no new-source first hit. This is
limited visibility evidence, not full-frame, whole-film or physical
appearance acceptance.

The architectural increment brought root `17112` to 111 of 175 drawable
owners represented by adopted source geometry. The following lamp increment
supplies the remaining 64. Its rejected stock-cell alternative had exterior
coverage but introduced false internal ray hits; it did not qualify a lamp
reconstruction. Original surface appearance, historical GameCam and full film
fidelity remain separate work under the open parent.

## Adjacent es06 lamps

The source remains `kkrieger3383.k` SHA256
`85be9d4da4a14be8090cc21d23a220ad81dbde218eaaf52c47ba0491d0ee71fb`
at the original revision linked above. The retained root `17112` evaluation
includes the final Bend `17102` after the repeated lamp placements, in the
same local `(X+80,Y−25,Z)` gallery chart. The source boundary is nominal finite
vertices from exact authored binary32 controls with host binary64 transforms;
it is not retail x87 or historical GPU bit identity.
[Approved complete finite adoption](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7725491895).

| Primitive family | Source owners | Exact shared prototypes | Authored material | Casting owners |
| --- | ---: | ---: | --- | ---: |
| 14689 | 8 | 4 | timber | 8 |
| 14664 | 8 | 5 | timber | 8 |
| 14661 | 32 | 8 | vault_wood | 0 |
| 14662 | 16 | 7 | porcelain | 0 |

The 64 `es06_source_lamp_XXX` IDs preserve the original drawable ordinal.
Their 24 `es06_lamp_exterior_XXX` geometry selectors share exact local source
pieces and use ordinary translation-only instances. Owners 31/39 are an exact
positive sharing control. Owners 127/135 remain distinct because their source
coordinates differ by a retained `2^-47` residual; rounded shape hashes are
not used to merge them. All 576 source vertices,448 original faces and192
nonplanar quads remain accounted for. The original Engine first-corner fan
produces 896 instanced triangles, with 368 triangles stored in the shared bank.
No source VM, invented cap, sheet extrusion or artificial cell decomposition
is part of this adoption.

All original faces are active. MatLink uses `(0,0)`, UV channel 5-to5 edits do
not select geometry, and the retained render pass is 0. Material base flags
768 (`0x300`) contain depth read/write and neither double-sided nor inverse
culling bits. Source material multipass bit `0x04` supplies the shadow pass;
the separate owner ShadowEnable state determines the 16/48 caster split.
Primary support is front-only with original winding. Registered point-shadow
queries use the documented modern two-sided finite segment translation;
this is not a claim of original stencil-shadow pixels.

Each lamp keeps one material and one whole-owner exclusion identity. A primary
ray starting inside an outward face rejects the outgoing back face; it may
later enter another front-facing part of a concave exterior. Nearest hits use
the finite kernel's separate binary32 operations. Ties use computed distance,
ordinary object ordinal, then authored prototype face order. The source join
retains the original triangle ordinal for every instance;31 owners permute
that order when sharing a prototype. This does not claim historical raster
edge ownership or native image parity.

Admission retains the finite basis/Gram, plane, complete canonical-corner,
winding, enclosure and packed-transform checks. The received construction
boundary allows at most `2^-20` component error against the nominal world
corners. The source table contains 119 shared prototype vertices with multiple
rounded corner spellings, with maximum gap `2^-22`; these are preserved and
are not described as an exactly welded or watertight mesh. The finite scalar
edge rules remain the explicit boundary. Original UV bitmaps, glow and bump
appearance are still translated to the existing authored materials.

The nine retired staging objects are `lamp_housing_0`, `lamp_core_0`,
`lamp_grille_0`, and their `_1` and `_2` counterparts. This is the approved
editorial replacement of three es06 placeholder assemblies by the complete
source family, not a one-to-one geometric equivalence claim. Shared recipes
and es07 fixtures 3–5 remain. All 541 other objects, 314 convex selectors,
original layout records, three gallery camera shots, six lights, scene bounds,
624,000-tick duration, three master windows, peer sources and score are
unchanged. The resulting gallery has 605 objects and 388 used fields.

Finite timber and vault-wood objects retain stationary `solid_surface` color
and bump. Their geometric normal and hit depth remain independent of the
shading normal. The existing rounded brick postlight material stays on
ordinary disjoint peers; selected finite postlight is refused. The existing
bloom radius 1/intensity 0.17/threshold 1.2 and Reinhard exposure 1.35/gamma 2.2
remain unchanged. The shared complete conditional radiance/effects proof runs
once and keeps its existing static-receiver and normalization premises.
The gallery already declares the explicit point-shadow policy required by
the newly admitted finite material/effects combination.

The gallery's existing local resource setting now declares 8,388,608 pixel-work
units. This finite allowance was reviewed from the complete prospective upper
6,232,603 before the first necessary admission; no deliberate failed 4 Mi
materialization was used to justify it. The 64 MiB aggregate host proof ceiling,
33,554,432 geometry-work allowance, 8 MiB source/blob limit and all other player
limits remain unchanged.

Both first complete ordinary and portable admissions pass. They report
6,223,195 pixel-work units, 25,282,403 directed geometry-proof units and
52,927,877 charged peak proof bytes. The finite construction charge is
1,615,628 bytes; ordinary DAG preparation is 2,411,315 bytes. Each packed scene
has 136,116 bytes, with distinct ordinary/portable transform encodings. These
are accounting quantities, not measured GPU time or process RSS.

Both admitted states receive all 896 instance-triangle source joins and
896 isolated-owner ray controls. Maximum canonical world-corner error is
4.818437986386925e-7, maximum controlled ray-depth error is
4.7452747706927534e-7, and minimum controlled normal dot is 0.9999999340208046.
All ten packed camera segments remain outside the padded lamp enclosures;
minimum clearance after the conservative near-corner sphere is
2.161946876853107. These are bounded source/geometry controls, not a rendered
film or an all-ray error theorem.

Actual ordinary linked source generation produces a 1,910,906-byte primary
and a 1,810,224-byte shared Prepare/Refit translation unit. All three entry
keys changed; the 2,186-byte ordinary linked compositor retains its previous
source. Exact-source DXIL/IR checks and one child/master original export with
both readers remain separate prerequisites before final integration. No old
package or uncompiled source is presented as new native qualification.

The rejected 576-cell alternative is retained as a semantic control, not a
minimum-cell impossibility claim. At its received interior witness, separate
cells hit an invented interface at 0.110664673 and ordinary minimum-union stock
hits at 0.103785234, while the actual two-sided source exterior is 1.493776809
away. Its synthetic interior-light witness also distinguishes per-cell from
whole-owner exclusion. The new actual finite consumer rejects that outgoing
primary exit, reports the two-sided exterior at 1.4937769174575806, misses the
short interior-light segment and honors whole-owner exclusion on the longer
segment. These are synthetic owner queries, not observed historical shadows.
Raising the host cap would not repair the stock cells' artificial surfaces.
The selected finite route keeps the original oriented exterior and the
existing material/effects/owner contracts instead.

Together with timber and architecture, this increment maps geometry for all
175 source owners of `sc.es06` at the stated boundary. It does not close
parent 114: original material/bitmap appearance, other assemblies including
es07, source animation/camera and complete visual/audio fidelity remain
separate obligations. No physical RTX acceptance is claimed.
