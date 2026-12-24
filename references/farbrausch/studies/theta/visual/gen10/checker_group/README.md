# Actual isolated checker wall: existing assembly3/RGR1 geometry component

This source-only stock component proof builds on the private
[isolated source owner manifest](../owner_manifest/README.md), not a new
public view, actual source target, camera/material renderer, package or
linked scene. No source soundtrack/audio or historical prior is used.
The original visual inputs and source-local rigid X rebase are unchanged.

## Exact reusable stock geometry

The existing source `assembly@2` wall uses one actual 6×1×1 box with
bottom-origin/crease flags15, original geometric transform, one cubic
UV projection, original rigid outer transform and source range433/pass0.
`nw06_static_group.assembly` already accepts the same recipe with only its
version field changed to3. No new primitive or steps, no subdivision
approximation, no duplicated closed cube interior faces. By contrast,
stock `assembly@6` unit box has12 triangles and subdivided-box uses
4-way subdivisions at each level, not the actual6×1×1 face topology.

Before emitting the local RGR1 sidecar, rederive the prior exact isolated
source manifest and run its scoped preflight, then independently count
prospective existing role3 directory rows: 2 each Scale/Rotation/
Translation, 1 Extra/Primitive/Tessellation/Step/Placement/Assembly/
RingIndex, 26 FaceIndex, 104 Corner, 52 TriangleFace/ TriangleCorners,
0 Ring. Existing wire header 32 bytes + 15×8 directory bytes + each
row's declared uint32 width yields exactly 3,424 bytes. The actual existing
stock `group.payload` matches this count and independent
`nwp_retained_geometry_recipe.decode(static_group=True)` accepts its exact
local owner10/resource150/ordinal0/role3 and numeric topology/UV bounds.
The local existing parameter-shape cost is 3,533 bytes; it is not the
future actual view owner's parameter metadata/cap reservation. The
separate source range remains433/pass0; RGR1 geometry component alone
is not an actual material/draw routing contract.

Compare every original source polygon's lattice keys and fan triangle
indices to the stock reader's tables; the typed packet preserves exactly
26 quads/104 corners/52 triangles in source order. Every stock assembly3
binary32 position, normal, UV is compared to the prior actual assembly2
positions/UV and independent outward cross-product normal, with maximum
residuals 1.271566e−6, 2.106023e−16 and 3.576279e−7 respectively. The
finite source-local radius is 28.08914381037628 source units. Four exact
reader negatives (zero owner, malformed directory, invalid triangle lane,
nonfinite SRT) reject. No HLSL/native execution. Exact packet SHA256
`e9329350361ffd3bb8a5542146a641c0e18f48f5e4897964679ab9b3e0ed5870`.

## Genuine remaining reusable route

RGR1 role3 is already used by retained RDL8–10 static-group composition;
that path does not admit the actual existing checker RPI1 (`channels15@4`).
RDL12 has RPI1, but its source/reader/layout admission is specifically
coupled to assembly6/RPG1 and existing inward shell, Dots, lit/caster and
shadow-mask contract. The exact actual checker has no inward shell, no Dots
and no shadow casting. These distinct historical contracts are not loosened
by this proof. A future reusable direct-view route must independently design
and review the composition/reader ownership combining these two existing
stock typed components, real fixed camera/one unshadowed source light and
original multipass material; no dummy source or fabricated source history.
Whole actual view, resource/parameter/materializer budgeting, public
operator registration/engine/native/RTX/CI and timeline remain unadmitted.

Run from the repository root:

```
PYTHONPATH=tools python -O references/farbrausch/studies/theta/visual/gen10/checker_group/source_group.py ORIGINAL.k
```

This reproduces `source.receipt.json` using the pinned original visual
source and existing source/stock readers. Optional `--write-receipt` creates
an unused destination only. No standalone binary geometry or image is
committed; the editable source control remains the real wall recipe.
