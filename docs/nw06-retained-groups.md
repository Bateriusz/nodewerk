# Two retained material groups on one depth buffer

The editable [neutral graph](../fixtures/graphs/channels15/neutral-two-group.nwgraph)
pairs two meshes with independent images and model tracks. Try the
[image edit](../fixtures/graphs/channels15/neutral-two-group-edited.nwgraph)
at ticks 6000 and 21000. A color change to the auxiliary pattern leaves both
geometry recipes intact. Recreating the bank still runs its complete INIT.

## Source contract

Connect `nw.render.retained_passes@7.0.0` to an ordinary frame/GPU Present v1.
Use separate initialization producers, each with a single `out` edge. Every
producer is required except the shared translation. Neither history nor
unreachable nodes are admitted.

| Group | Logical mesh | Logical image | CPU model |
| --- | --- | --- | --- |
| 0 | mesh | texture | model_transform |
| 1 | mesh_aux | texture_aux | model_transform_aux |

The types are `nw.mesh.assembly@3.0.0`, `nw.texture.channels15@2.0.0` and
`nw.scene.affine@2.0.0`. The optional CPU `scene_translation` is affine v2
with translation only. All affine clocks agree. Across the two models and
shared translation at most six stages, eight terms and 64 key rows are
available. Per-track limits remain three stages, four terms and 32 key rows.
The model's continuous translation and scale bound must preserve the admitted
position sphere. All motion is evaluated in frame vertex roles.

Use the [source6](nw06-retained-images.md) duration, reduced content aspect,
camera, grade and two independent light rows. Sampling is
`uv0_wrap_aniso4_v1` and the output view is `receiver`. The JSON parameter
`receiver_materials` has version 2 and two ordered rows. Each row has an
integer `id`, RGB `ambient`, `mesh_input`, `texture_input`, `model_input`
matching the above columns, and a boolean `casts_shadow`. Material IDs are
distinct and must identify each group's sole range.

Assembly v3 admits boxes and capped cylinders. For cylinders use
`tessellation=[N,1,1]`, N from 3 to 32, and flags 0 for centered or 2 for
bottom at zero. Radius is 0.5 and height 1 before transforms. Each ring
uses the frozen binary32 basis. Sides have smooth radial normals and a
0/1 UV seam. Each cap has its own hard normal. Cylinder cost is 4N
triangles. Across both groups allow 64 live prototypes, 2,048 placements
and 16,384 triangles. Each group's placements share one material and one
source pass. Both integers are in 0 through 65,535.

Each placement accepts 0 through 48 ordered steps. Use `position_srt` and
`uv_srt` with mask zero, or `uv_project` without a mask. Geometric scales
are positive in [2^-16,4096]. A forward UV map admits signed zero and tiny
normal binary32 scales. Projection chooses the dominant absolute component
of the staged geometric cross product, preferring X then Y then Z on ties.
Normals use inverse scale and the same rotation at each step, with a single
normalization after assembly. Finite position and UV bounds are 128 and
4096 respectively. Degenerate triangles and nonfinite intermediates fail
admission. Older source and wire versions retain their existing semantics.

## Storage and lifetime

RDL6 is an NWP v1 draw bank. Its 16-word header holds the magic
`0x364c4452`, version 6, draw count, table ID, group count 2, two
width/height/branch triples, caster mask, then four zero words. Each 32-word
row carries the group in word 27 and source pass in word 28. The index ranges
are contiguous and exactly cover the common VB/IB. Every draw has a unique
argument command and a dense draw ID and order.

Each group owns one RGR1 role-3 recipe. Its 15 sections retain the producer
layout plus a per-prototype ring index and exact canonical ring words.
Both readers check each role-3 Rotation and Assembly basis independently.
Generated zero coefficients must be positive zero. In binary64, every row
dot product must match the identity matrix within 2^-22 and the first two
rows' cross product must match the third row within 2^-22 per component.
This allows for rounding the source rotation once to binary32 while rejecting
collapsed, scaled and reflected bases. Once the reader has checked the
section sizes and ordered fan coverage, it evaluates up to four live
corners per face. It rounds each operation to binary32, flushes subnormals
to signed zero and rejects nonfinite intermediates, even when a subsequent
projection would replace them. Final positions and UVs obey the same bounds
as the source. Triangle cross products and transformed normals must have a
squared length above the binary32 value of 1e-20 before normalization.
The table and both recipes are uploaded before any INIT dispatch. The
shared geometry kernel binds vertices u0, indices u1, table t1, recipe t0.
Each dispatch obtains its destination from that group's ambient row and
writes absolute indices. Separate private channels15 image and work buffers
are initialized afterward. NFS1 relocation rewrites the owner table, IDs
and command bindings. Internal geometry section references stay local.

Every frame clears the twelve shadow faces, even with no casters. Selected
groups draw in ordinal order on each face. One camera clear precedes both
ambient draws. Both groups then receive light 1, both receive light 2, and
each receives its own post multiply with exact depth equality. Output uses
the ordinary stateless clock and the shared presented buffer. The bank's
first ambient argument identifies a linked body for all four caster masks.

| Casters | Draws | Total resources | Roots |
| --- | ---: | ---: | ---: |
| Neither | 8 | 37 | 11 |
| One | 20 | 49 | 12 |
| Both | 32 | 61 | 12 |

INIT dispatch count is the draw count plus three and both image chain
lengths. The two neutral variants each request 37 INIT dispatches and
78 shader roles. The [source fixture](../fixtures/graphs/channels15/source-two-group.nwgraph)
requests 48 INIT dispatches and 89 shader roles. It covers two selected
branches of the final project. The shipping production stays unchanged.
See the [source notice](../fixtures/graphs/channels15/two-group-NOTICE.md).

## Verification boundaries

The shared Python and C++ readers validate shapes, commands, ownership and
relocation. The source verifier additionally binds recipe hashes, root
bindings and actual shader slots. The
[frozen controls](../fixtures/graphs/channels15/two-group-lit-spec.json)
are CPU expectations. The neutral Windows proof must check the actual
same-adapter readbacks, hot/cold identity and first-failure evidence.
The explicit source qualification additionally owns the two source frames.
Neither portable decoding nor the CPU checker establishes native pixels.
Whole-scene coverage, physical timing, motion fidelity and owner acceptance
remain open in [NW-43](https://github.com/Bateriusz/nodewerk/issues/112).
