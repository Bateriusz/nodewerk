# Editable retained ordered surfaces

`nw.render.retained_passes@10.0.0` combines two existing static lit groups with
one procedural box prototype, one procedural sphere prototype and ordered
opaque/additive instance batches. It lowers to RDL7. Earlier source and wire
versions keep their existing contracts.

This capability implements the [reviewed Counterorbit R2 design](https://github.com/Bateriusz/nodewerk/issues/238#issuecomment-7678601254)
and its bounded-arithmetic correction. The complete authored example is
[`samples/theta/counterorbit.nwgraph`](../samples/theta/counterorbit.nwgraph).
Source reconstruction, Common native execution, original-renderer image
comparison and physical playback have separate evidence scopes.

## Source graph

The complete small editable example is
[`neutral-ordered-surfaces.nwgraph`](../fixtures/graphs/channels15/neutral-ordered-surfaces.nwgraph).
Every producer is an initialization node with no inputs. Every producer has
one owning renderer edge, and every node belongs to the closed graph ending
in one ordinary frame/gpu `nw.render.present@1.0.0`.

| Renderer input | Producer | Residency |
| --- | --- | --- |
| `mesh`, `mesh_aux` | `nw.mesh.assembly@3.0.0` | logical |
| `texture`, `texture_aux` | `nw.texture.channels15@2.0.0` | logical |
| `model_transform`, `model_transform_aux` | `nw.scene.affine@2.0.0` | cpu |
| `body`, `shell` | `nw.mesh.assembly@4.0.0` | logical |
| `texture_add`, `texture_add_aux` | `nw.texture.channels15@2.0.0` | logical |
| `model_0` through a dense prefix ending at `model_7` | `nw.scene.affine@2.0.0` | cpu |
| optional `scene_translation` | translation-only `nw.scene.affine@2.0.0` | cpu |

At least one additional model is required. Each model ordinal must be used by
a batch; a body and shell may refer to the same ordinal. All affine inputs
share the exact rational clock. The two lit groups retain their material,
model, caster and source-pass bindings. Images are square powers of two from
2 through 1024, each with one source15 branch. Existing image, geometry,
affine, camera, grade, aspect, finite-value and source-spelling rules apply.

### Procedural prototype recipes

Assembly4 has one JSON `recipe` parameter. A body recipe is:

```json
{"version":4,"kind":"box","levels":2}
```

A shell recipe is:

```json
{"version":4,"kind":"sphere","sectors":12,"stacks":8,"uv_scale":2,"uv_offset":[0.125,0.125,0.125]}
```

The centered unit box supports one through three subdivision levels. The
unit-diameter sphere supports 8–32 sectors and 4–24 stacks. UV scale is
0.25–8 and each offset is within −1–1. Both packet readers reconstruct exact
canonical topology and evaluate the actual finite packet. Edits that produce
invalid normals, degenerate geometry or a cylindrical projection axis at or
below `2^-36` squared radius are rejected. Numeric source acceptance does not
promise bit identity between CPU reference arithmetic and GPU intrinsics.

RDL7 uses bounded quarter-turn sine/cosine polynomials for camera, model and
instance rotations, and a bounded signed-quadrant polynomial for cylindrical
U. The sphere cap uses frozen nearest-even reciprocal words for 8–32 sectors.
Raw subnormal UV offsets preserve the staged signed-zero result without
feeding a subnormal control into native floating-point arithmetic: a zero
scaled coordinate takes the offset's sign, and a nonzero coordinate is
unchanged. True ±0 controls retain ordinary IEEE addition signs. Raw U=0
and U=1 remain distinct across the cylindrical seam; neither wrapping nor
seam repair is applied to vertices. The same offset rule is used by both
packet readers. Source numbers keep the existing finite normal-or-zero
admission; the wire reader also accepts raw subnormal UV-offset words.
These operations preserve accepted edits and packet bytes.

The [reviewed numeric correction](https://github.com/Bateriusz/nodewerk/issues/238#issuecomment-7679602848)
records finite-domain arithmetic, coefficient and operation-error bounds.
Local initialized normal and UV errors must remain within `2e-5`; precise
shader annotations alone are not evidence of this bound. Source world and
projection bounds and the fixed stable-sample/edge qualification have
separate stated domains. Native INIT observation, source-image fidelity and
physical acceptance remain distinct evidence obligations.

Topology, stencils, ordered normal fans and frozen ring words are immutable
typed data. Two fixed 64-thread INIT kernels generate the expanded vertices
and indices. Editing level, resolution or UV controls changes the packet;
it does not generate a different prototype kernel or upload a final mesh.
The two kernels use 19,248 bytes of group shared position storage and one
workgroup per prototype.

### Materials, lights and batches

The `receiver_materials` JSON has `version:3` and exactly five rows in this
order:

1. Two `role:"lit"` rows, retaining the assembly3 material fields and ports.
2. One `role:"opaque"` row with `id` and `rgb8:[r,g,b]`.
3. Two `role:"additive"` rows with `id`, `pass:0`/`pass:1` and
   `texture_input:"texture_add"`/`"texture_add_aux"`.

All five IDs are distinct uint16 values. IDs do not sort draws. Opaque batches
write shared depth and use back-face culling. Additive batches are
double-sided, use LESS_EQUAL depth without writes, add source RGB to
destination RGB and preserve destination alpha. Their image sampling is
wrapped bilinear within a mip and max-axis trilinear between mips. The two
lit groups retain their source15 aniso4 post-multiply behavior.

The `lights` object keeps `shadow_size:512`, `shadow_near` and `shadow_bias`.
Its one through eight rows contain exactly `id`, `position`, `rgb`, `gain`,
`range` and boolean `shadow`. IDs are distinct positive uint16 values.
At most four rows enable shadows. Light order is authored row order. Every
shadow-enabled light owns six dense private depth faces, including when
both lit groups disable casting. Empty faces are cleared and read as empty.
Unshadowed lights have no shadow descriptors. The ordinary main color/depth
pair is bound and cleared once after all shadow passes.
Only shadow-enabled rows require `shadow_near < range`; an unshadowed range
may equal or be below the near distance used by other lights.

The required `instances` parameter has this shape:

```json
{
  "version":1,
  "batches":[
    {"prototype":"body","material":30,"model":0,"count":1,"batch_scale":1},
    {"prototype":"shell","material":40,"model":0,"count":4,"batch_scale":8,
     "normal_step":0.001,"rotation_step_turns":[0.188,0.176,0.09]},
    {"prototype":"shell","material":50,"model":0,"count":5,"batch_scale":1,
     "normal_step":0.001,"rotation_step_turns":[0.188,0.176,0.09],"inner_scale":0.89}
  ]
}
```

There are 1–12 nonempty batches, in opaque, additive0, additive1 order; all
three material roles must be used. Bodies have count one. Shell count is
1–32, normal step 0–0.01 and each repetition rotation is within ±1 turn.
Optional shell `inner_scale` defaults to one and is within 1/16–4.
`batch_scale` is positive and within 1/16–96. Per instance, the vertex shader
applies normal displacement, the successively multiplied rotation, inner
scale, batch scale and the referenced affine model in that order. Continuous
radius checks include displacement and accumulated rotation; the existing
radius 128 limit is unchanged.

An optional `screen_layers` JSON accepts one existing version2, full-frame,
linear, same-channel subtract layer. Its explicit local tick keys apply after
the retained color grade. A containing composition still owns its ordinary
score, titles and master clock.

## Wire and capacity

RDL7 has a 128-byte header and 128-byte draw rows. The header records the two
lit groups, batch/light/caster masks, four image dimensions, four stored
triangle counts, instance total and charged frame triangles. Rows identify
complete absolute prototype spans and an extra-surface batch ordinal. Both
readers reconstruct every row and the complete INIT/frame schedule, enforce
injective local resource/root/shader ownership, and require identical bodies
on linked re-entry.

The two RGR1 static groups and the two `retained_prototype_v1` sidecars are
owned by the same draw table. Prototype packets use the canonical 13-section
layout in the approved design. Both readers compare all canonical words,
including anchors, stencils, aliases, fan order, triangles and frozen rings.
Raw prototype SRVs have their distinct binding slot 15; old RGR1 stays slot 14.

Existing limits remain: 16,384 stored triangles, 64 aggregate prototypes,
2,048 authored placements including instance multiplicity, 131,072 expanded
single-view triangles, 262,144 frame-submitted triangles and 80 draws. Image
packed data plus both work planes total at most 64 MiB. All six package arrays
are checked against 4096 before DXC whenever RDL7 is present, in direct and
linked lowering. Existing 8 MiB blob, 16 MiB section, 64 MiB package and
256 MiB decoded limits remain in force.

Direct FHD and QHD output fit the ordinary 64 MiB buffer limit. Direct UHD
requires 132,710,400 bytes and is rejected before DXC. Linked UHD retains the
existing cue-buffer admission and is qualified through the ordinary master
route. The player charges the largest actual aligned initialization upload
in every frame slot; retained prototypes do not obtain a special memory
exemption.

## Authored source and evidence boundary

The opt-in helper `tools/ci/theta_ordered_surfaces_source.py` accepts the
pinned original `theta_final.k` and writes a normal editable graph plus scalar
source receipts:

```sh
python tools/ci/theta_ordered_surfaces_source.py --project /private/theta_final.k --out /private/counterorbit.nwgraph
```

It preserves the qualified two lit groups, source clock/camera/common echo,
adds four opaque bodies and 91 shells, all five materials, four images and
eight authored point lights, and preserves the #237 subtract keys. It reads
those same keys from the shipping retained renderer when regenerating the
adopted graph; it does not depend on the earlier six-box film representation.
Its checked direct inventory is 102/13/760/393/20/212
RES/PARM/INIT/frame-body/RSIG/SHDR. The ordinary sample and master consume the
saved graph directly. The helper is an optional source comparison; it is not
part of playback or mandatory demo CI. The adjacent
[`counterorbit.source.json`](../samples/theta/counterorbit.source.json) records
the source hashes, authored inventory, source-pass mapping and representation
residuals. The sample's delivery manifest includes this receipt.

Original pass 0 ties depend on an allocator-derived sort key. The Common order
is explicit opaque-before-additive. The reviewed geometric separation and
bounded emitted arithmetic cover the particular body/background swap. The
frozen stable-depth samples and full complementary-order captures are separate
native checks; no general clipped-edge interpolation bound is inferred from
scalar floating-point bounds. Original
frustum/importance light culling is distinct from the eight authored Common
contributions. Repeated source matrices and the compact affine Euler
representation have a measured residual, not an asserted exact match.

Full-source qualification binds captured INIT geometry, independent
numeric/source controls, ordinary and edited native frames, direct/linked
clock and title/subtract joins, executable donor rejection and ordinary profile
exports. The [PR 242 receipts](https://github.com/Bateriusz/nodewerk/pull/242)
identify each exact source commit, base, run and attempt. The temporary native
observers and receivers remain available at those qualification revisions;
they do not become shipping runtime code or mandatory demo CI. Earlier
six-box and subtract-only receipts retain their original source scope.

These records do not establish original-player pixel identity, physical RTX
playback, recovery of the original soundtrack or completion of the later
unbuilt Theta film.
