# Editable indexed cage and grouped raster v5

`nw.mesh.indexed_cage@1.0.0` authors a closed polygon cage with explicit half-edge pairing. Its logical `out` port feeds `nw.residency.generate_mesh.mesh`, which feeds the primary `mesh` input of `nw.render.raster_passes@5.0.0`. The auxiliary mesh input follows the existing generated box/subdivision chain. Both groups use the same camera, targets, presentation clock and ordinary post-filter route.

## Edit and export the neutral fixture

Open [smooth.nwgraph](../fixtures/nw06/indexed-cage/smooth.nwgraph) in Studio. Select the `cage` node and edit its `recipe` string. Change the apex position, save the scene, reopen it and export through the usual Studio export action. The companion [creased.nwgraph](../fixtures/nw06/indexed-cage/creased.nwgraph) uses the same polygon positions and UV values with two normal creases. The [linked film](../fixtures/nw06/indexed-cage/cage-film.nwgraph) presents smooth, creased and smooth again. The last cue reuses the first cue's immutable mesh bank.

```sh
python tools/nodewerkc.py validate fixtures/nw06/indexed-cage/smooth.nwgraph
python tools/nodewerkc.py compile-package fixtures/nw06/indexed-cage/smooth.nwgraph smooth.nwp --dxc /path/to/dxc
python tools/nodewerkc.py export fixtures/nw06/indexed-cage/cage-film.nwgraph cage-film.nwp --dxc /path/to/dxc
```

The linked fixture authors a Full HD canvas. The ordinary composition profile selects the linked output extent. The standalone specialized Windows player and the complete linked player take their existing export routes.

## Recipe fields

| Field | Meaning |
|---|---|
| `version` | `1`. |
| `subdivisions` | Zero, one or two passes. |
| `positions` | XYZ records in object units, independently indexed by corners. Each lane is in `[-64,64]`. |
| `uv0` | Independent UV pairs. Each lane is in `[-32,32]`. |
| `faces` | Ordered rings of three to eight `[position_id, uv_id]` corner pairs. The first corner is the triangle fan anchor when the face is emitted. |
| `twins` | One reciprocal opposite half-edge ID per corner, in flattened face order. A half-edge starts at its corner and ends at the next corner in its face. Its opposite reverses the endpoint position IDs. |
| `creases` | One symmetric bit mask per half-edge. `1` preserves a position crease, `2` splits UV interpolation and `4` splits the normal fan. Combine bits for separate attributes along the same edge. |

Index every array from zero. The surface must have a reciprocal mate for each half-edge. A position record may occur in multiple separate incident cycles. Each closed cycle has two to 32 corners. Within each original face, an unsplit fan can occupy one contiguous cyclic run, including a run across the first and last corners or a run covering the whole ring. Matched equal-endpoint edges in such a run retain their original corners and order during subdivision. Emitted triangles still require distinct vertex indices. A crease-bounded channel sector can contain a single corner. A UV change across an edge requires the UV crease bit. A normal crease can preserve the existing UVs.

Admission bounds each recipe at 512 KiB, 2,048 position records, 4,096 corners and 1,365 faces. Save the text `recipe` as the editable source. The compiler constructs the vertex and index bytes during ordinary lowering.

## Numeric and package contract

The CPU baker parses finite decimal values as exact ratios, rounds to signed Q40 and evaluates face means, edge positions, even corners, and sine-weighted normal fans using integer arithmetic. Division rounds to nearest even; the two normal branches compare exact squared values. The last step packs little-endian binary32 words in XYZ, normal and UV order with canonical positive zero. The original source format, animation and skinning are separate authoring concerns. [Evaluator](../tools/nw06_indexed_cage.py) · [Approved design](https://github.com/Bateriusz/nodewerk/issues/234#issuecomment-7675762020)

`nw.mesh.indexed_cage@2.0.0` accepts the same cage fields with recipe version `2`, one or two subdivisions, and a `source_halfedges` array. The array assigns one dense rank to each authored corner in face-ring order. Reciprocal twins use ranks that differ in their low bit. Each subdivision derives the retained face, appended face sequence and output fan anchors from that edge order. The stock subdivision stencil, vertex payload and normal fans are shared. Source order changes the emitted index sequence through the existing typed cage upload. V1 continues to use its original face traversal and fans. [Approved source-order design](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7715024246)

The v5 RPT4 table gives the cage and the room separate zero-based indexed ranges. The logical cage's 32-byte vertex records and u32 triangle indices enter their own typed initialization payloads and are uploaded once before the group draws. The Python and C++ readers check ownership, dimensions, finite field ranges, the unit normal interval, triangle order and index domain. Independent ordinary-source replay compares the exact typed parameter bytes, so a valid one-ULP vertex change or valid index permutation still requires the corresponding authored edit. [Python wire contract](../tools/nwp_raster_cage.py) · [Native wire parser](../src/package/nwp_raster_multipart.inl)

The output pair allows up to 65,536 vertices and 98,304 indices, or 2,490,368 bytes. Linked re-entry shares the complete identical cage bank and emits the full frame command sequence for each cue. The linked compiler checks the completed resource, parameter, initialization, frame, root and shader record counts before DXC. Distinct banks count towards an aggregate 8 MiB immutable cage limit inside the existing NWP limits. Memory admission includes the largest initial upload rounded to 65,536 bytes in each frame slot. A source at the vertex limit can set a 4 MiB ring with two frame slots when the vertex payload is the largest initial upload. The v4 section surface uses its existing RPT3 wire version and shared range layout.

## Two point lights in grouped raster v6

Use [two-points.nwgraph](../fixtures/nw06/indexed-cage/two-points.nwgraph) to author two independently editable point lights on an indexed cage and a generated auxiliary mesh. `nw.render.raster_passes@6.0.0` requires distinct `nw.light.point@2.0.0` producers on `light` and `light_aux`. Set a light's amplitude to zero to disable its contribution while keeping both inputs connected. Both groups evaluate each light with its own position, range, color and gain. Primary materials retain their existing camera-local specular setting. The auxiliary geometry admission checks its continuous vertex distance from each point.

The compiler specializes both vertex shaders and keeps the v5 RPT4 table, shared depth and draw schedule. Existing v5 scenes retain their original point and directional-light binding rules.

## Two directional lights in grouped raster v8

`nw.render.raster_passes@8.0.0` binds two distinct `nw.light.directional@3.0.0` sources in `light`, then `light_aux` order. Both are required. The authored direction points from the light toward the scene. The primary cage and auxiliary room use independent diffuse colors, ambient colors and gains for both lamps. Primary materials with camera-local specular also use each lamp's specular color. An opposite-facing normal suppresses that light's diffuse and specular contribution while its ambient contribution remains. Set a lamp's amplitude to zero to disable all of its terms.

V8 retains the v6 indexed cage, generated room and optional recipe-v1 RGB filter. V7 keeps its two point lights and recipe-v2 filter. The ordinary compiler specializes the two vertex paths with the admitted directional values. The RPT4 tables, graphics roles, resources and commands retain their existing contract, and source replay binds the generated programs to those values.

## Ordered mixed lights in grouped raster v9

The grouped v9 renderer evaluates distinct `nw.light.point@2.0.0` and
`nw.light.directional@3.0.0` producers in `light`, `light_aux`,
`light_extra` order. Connect the inputs consecutively starting at
`light`. The two grouped vertex paths evaluate the same ordering and
retain their own material controls. A point uses its authored range and
constant attenuation. The optional RGB filter uses the existing recipe-v2
pre-add and ordered frame-local passes. Existing grouped versions retain
their original admission, shader sources and package layout.

V9 also accepts `nw.camera.tracked@2.0.0` for a moving eye and a fixed
look-at target with world up. The camera recipe carries source clock and
half-open occurrence windows, a nonuniform cubic position curve with
Q16-phase keys, projection scale and clip planes. Packed cubic bounds
reject an eye that may pass through the target or its world-up axis. The
linked writer checks each occurrence's master-to-local clock origin.

## Neutral qualification

The [portable tests](../tests/test_nw06_indexed_cage.py) exercise finite arithmetic, winding, separate fans and crease channels, ordinary source editing, the two readers, and program rejection controls. The dedicated [Windows focused selector](../tests/focused_windows_indexed_cage.py) uses the stock WARP reader for both direct scenes and linked re-entry. Its [recorded run](https://github.com/Bateriusz/nodewerk/actions/runs/49136365700/attempts/1) observed five Full HD frames, exact paired direct/linked images, a 131,072-byte upload ring and 29,680 changed cage pixels between shared and creased normals. The independent receiver authenticates the selected attempt and rebuilds the exact source payloads and shader programs. This scope covers the neutral Common renderer and package contract.
