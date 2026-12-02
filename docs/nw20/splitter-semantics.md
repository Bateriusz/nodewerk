# NW-20: seeded splitter and ordered optics

This checkpoint makes the common geometry representable. It does not publish
a complete new shot or qualify the original raster, motion or playback.

## Exact source anchors

The pinned `splittercube` store is `p06/s017`. Its connected chain starts
at unit Cube `p06/s011`, converts it to a BSP with the decoded normal plane
classification epsilon, cuts it from seed 1 with edges .01/.15, probability
.10 and source budget 50,000, and generates the fragment faces with zero
explode. Three centered two-way Multiply records (`s014`, `s015`, `s016`)
repeat the result on Y, X and Z, then `p06/s010` applies uniform scale 9.34.
The probability is volume-dependent, and the plane normal and displacement
are sampled in each current fragment's bounding box. It is not a regular
axis grid or a noise-painted box.

The independent construction in
[splitter_reference.mjs](../../tools/nw20/splitter_reference.mjs) decodes
the actual original records, evaluates a source-derived seeded cut schedule,
and clips oriented convex polygons. The pinned generator's integer stream
uses the observed variant rather than standard MT19937. The model conserves
the unit volume with 2,990 retained cuts, 2,991 leaves and depth 42; the
packed plane/child encoding SHA-256 is
`dff2a14e370a55c725505f2b729656bb02a35950cfa556c21299279de13384fa`.
These are measurements of the independent convex-clipping model. This
is not an original runtime mesh dump: legacy floating-point clipping,
face merge and polygon/device behavior can still differ.

The relevant pinned source is
[static BSP operators](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_bsp_ops.ops#L147-L178),
[triangle and polyhedron construction](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_bsp.cpp#L1253-L1352)
and the [pinned random word implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/base/types.cpp#L3427-L3488).
No original source implementation or original media is imported. Source
analysis is based on the original project by Farbrausch, fr-062: the cube
(chaos, paniq, fiver2, ryg and kb), with its original CC BY-SA 3.0 attribution.

## Geometry representation and limits

The independent model can be lowered to a compact typed tree: each normalized
local plane is stored once with its two forward child indices. An ordinary
analytic film object supplies the true local cube dimensions and replica counts.
The geometry graph owns a conservative broad-phase box, not the visible shape.
A partition only has finite ancestor-clipped contacts. Inside the tiled
volume, physical cube exit faces cull but the neighboring cube's true entry
may be visible. Each shared cut can be found from either side. A parallel
ray creates no cut on its own; a coplanar ray still checks both adjoining
domains for other finite contacts. The initial ray far endpoint stays exclusive.
Coverage is decided before committing the nearest candidate so a clipped
front face does not hide a farther visible cut.

The depth, single-parent topology, finite plane norm and cube limits are
validated before lowering. Common, Fallback and Inline use the same local
ray parameter and coverage call; no new native API or scene wire field is
required for the geometry alone. The bound charges every possible record
per repeated cube, including exact seams, and additional coverage interactions.
The model's 8 copies therefore have a worst case of 23,920 finite cut
evaluations, not a sampled typical trace.

A separate actual-film fixed-time diagnostic successfully admitted this
2,990-record tree at 4,021,194 / 4,194,304 work units under the original
limits with a compact three-active-center fractional material. It compiled
the full Common and Inline shaders using a local development DXC. A
36-pixel CPU crop had 20 covered depths and complete finite alpha. This
does not measure performance or claim original-picture or native Windows
parity.

## The four real consumers and the still-missing controls

These are processing orders through each source Render graph, not operator
names inferred from the video:

| Clip | Effect dataflow from the actual source edges | Additional work beyond the common partition |
| --- | --- | --- |
| `c_pre_d` `p11/s014` | `s006` Render → `s011` Bloom → `s005` SSAO → `s052` DepthOfField2 | Animated center, independent camera up/orbit, reversed Bloom/SSAO order, then depth of field |
| `c_pre_e` `p11/s015` | `s025` Render → `s017` SSAO → `s056` Bloom → `s055` DepthOfField2 | Named scoped camera spline, independently moving lower/upper/tint window semantics |
| `c_post_aa` `p13/s021` | `s008` Render → `s018` SSAO → `s051` DepthOfField2 → `s052` Bloom | Independently generated spherical texture sampler; DoF before Bloom |
| `c_post_ab` `p13/s045` | `s032` Render → `s055` SSAO → `s056` Bloom | Same independent spherical texture family, no DoF in this shot |

The source DoF2 evaluates a depth-dependent circle of confusion around the
focal band. Its actual implementation uses half and quarter color fields and
a separate blurred depth input for foreground protection. A bloom-radius
change or uniform fullscreen blur is not its equivalent. See
[the original pass setup](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_ipp.cpp#L738-L816)
and the
[pinned CoC and composite shader definitions](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_ipp_shader.asc).
The optional ordered post path implements that dataflow with three explicit
sequences: Bloom → SSAO → DoF, SSAO → Bloom → DoF, and SSAO → DoF → Bloom.
It computes linear view depth from independently traced quarter-raster camera
rays, rather than deriving it from the image. Full color/depth, half color/CoC,
and quarter color/CoC and Z banks remain separate. The full RGB copy reuses
the normal bank only after the final AO stage in all allowed sequences.
Presentation alpha is finalized after the last stage.

The post uses a bounded half/quarter radial bilinear filter and a binary32
focal band. It preserves sharp foreground when the quarter-depth field falls
behind it and blends small, medium and large images as CoC grows. This maps
the source stage and resource dependencies; it does not claim exact old
hardware sampler or pixel equivalence. CPU crops still evaluate the full
raster dependency footprint. The optional profile charges one admitted
geometry ray per quarter-raster lane and 2,304 additional per-pixel filter
work units, within the existing work and dispatch limits. Scratch is
`32 × half-pixels + 40 × quarter-pixels` bytes beyond the existing post
allocation; package readers require exact stage order, grid and barriers.
Existing opt-out shaders, graphs, work and post sequence are unchanged.

No authored shot activates DoF at this engine checkpoint. The actual
camera, authoring, visual and pinned Windows/Ada requirements remain
open. For the transport proof, run
`python -m pytest -q tests/test_nw13_film_depth_of_field.py`.
The physical helper archive must include the same ordered post wire
contract without relying on repository imports.

Reproduce the construction from the pinned submodule with:

```sh
node tools/nw20/splitter_reference.mjs
node --test tools/nw20/splitter_reference.test.mjs
python -m pytest -q tests/test_nw13_film_partition.py
```
