# NW-20 checkpoint 2 — source-derived pilot behavior

This is a reference-specific analysis, not a claim that the current player
implements the original renderer. Baseline remains NW-18
`80db0278eb7389176d3695ad56f654f54fd3206d`; no NW-19 commit is imported.
The source is the same pinned Farbrausch revision recorded in [README](README.md).

## Corrected graph binding

The first checkpoint's static inspector mistakenly assigned the Camera's
saved selector 0 to port 0. In the current original class definition the
render-target port is named-only; it is unbound here. Bloom is the stack
input in slot 1. The loader initializes declaration slots, including slots
not present in older serialized records, and retains saved selection only
for appropriate input methods. The corrected resolver was evaluated on
both original binaries: 395 reachable party records, 29 pilot records,
no unresolved explicit bindings. This is not a general WZ4 evaluator.

Source references: [doc.cpp](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/wz4lib/doc.cpp#L1189),
[build.cpp](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/wz4lib/build.cpp#L116).
The mesh-to-render conversion and material type inheritance also matter:
the original builder can insert RenderMesh for Wz4Mesh-to-Wz4Render
consumers; ModMtrl derives from Wz4Mtrl. They are semantic dependencies,
not extra serialized records in the 29-record closure.

## All pilot records: behavior-to-baseline mapping

The entries below account for all 29 distinct reachable serialized records.
A proposed reuse is not proof of output equivalence.

| Original IDs | Effective role | NW-18 status / implementation decision |
| --- | --- | --- |
| p06/s018, s031; p09/s019, s029 | Named store/load of regular grid and sky | Existing graph reuse and named references; preserve independent material bindings. |
| p06/s019, s022 | Double-sided square; 32 centered repetitions | Existing transforms/repetition are relevant; film's signed solid geometry does not establish a zero-thickness sheet. Prove a suitable surface representation. |
| p06/s020, s023, s024 | Z quarter turn, identity, X quarter turn | Existing transform vocabulary; preserve all three orientations. |
| p06/s021, s032 | Ordered mesh Add of three stacks and outer cube | Existing geometry aggregation must be checked at visible surface boundary; solid CSG is not automatically equivalent. |
| p06/s028, s029, s030, s026, s027 | 1024-unit inverted sky cube, material assignment, black Flat shader, material | Test equivalent inward-only coverage, depth and black output. Current directional miss radiance is not proof. |
| p09/s015 | Clip 48–64, normalized local time | Reuse existing tick clock and cuts. Full 15-shot/8-overlay schedule extracted separately. |
| p09/s017, s026 | Identity render transform; group render | Reuse scene composition; preserve implicitly converted meshes and shared environment. |
| p09/s018, s028 | ModSlice controls and SphereSlicer coverage/tint | No equivalent dynamic spatial discard demonstrated by existing static material fields; test ordered visible-hit behavior and independent tint. |
| p09/s023, s024, s025 | Phong shading, assign and compose material | Static materials exist; original front/middle/back response with specular disabled needs evidence, not an arbitrary roughness preset. |
| p09/s020, s063 | Light environment, point and directional lights | Fog disabled. Two lights without shadows. Existing point-light evaluation alone does not establish directional or three-component equivalence. |
| p09/s021, s065 | SSAO followed by screen-composed Bloom | Existing shading and Bloom are starting points; depth-driven AO and channel-dependent broad blur/composition have not been established. |
| p09/s022 | Mode-2 camera, nonlinear distance and orbit | Editable NW-18 camera fragment generated, source curve checked at every sample; native compiler test added. |

Geometry evidence: 96 distinct zero-thickness grid rectangles (192 oriented
faces), 6 outward cube faces, 6 inward sky faces. Grid half extent 16.4375;
layer coordinates -15.5 through +15.5 on each axis. These are geometric
rectangles, not a count of the actual triangulated vertex/index buffer.
The source geometry is aggregated before the material is applied. The
one-sided material and doubled windings must not be conflated.

## Concrete tests and authored camera

[The checked-in report](pilot-semantics.json) contains the original effective
field, material, light, SSAO and Bloom controls. Source code paths include
fr062_ops.ops and fr062.cpp, wz4_mesh_ops.ops, wz4_demo2nodes.cpp,
wz4_modmtrl_ops.ops, and the original SSAO and Bloom Render/Simulate routines.
Script lines beginning with # are comments according to the original scanner;
they are not executed control expressions.

At local time 0, the mathematical ray from (0,0,0) in direction +X encounters
a geometric candidate at 0.5. Nine preceding candidates are discarded;
the first visible one is at 9.5. The field uses frac(15.02500057220459/r +
0.5 - 0.5*u), with distinct coverage and tint intervals. This witness
deliberately tests candidate continuation rather than just nearest geometry.
It is an analytical source witness, not a captured D3D9 pixel. Coplanar rays,
ties, exact original float/raster boundaries and singularities need care.

The material's Phong flag word 7 enables front/middle/back lighting, not
specular. Ambient is #042428; one point and one directional light have
distinct color contributions. Fog is off. SSAO uses depth and low-resolution
depth inputs, then Bloom applies mask/blur and screen composition. The
report records effective values, including defaults for absent serialized
words. No decision to implement a historical shader or renderer is implied.

[Camera input](pilot-camera.json) uses the existing NW-18 CameraShot and
TypedTrack format, 824 keys per track at up to 400 samples spacing. The
source camera is reflected across X to match the existing right-basis
construction. Zoom 1.5 gives a vertical field of view of 67.380135 degrees;
near/far are 0.125/1024. The per-sample source comparison covers 329144 ticks
and the float32 encoding sensitivity estimate gives position error below
0.0001 world units. This is an engineering choice, not a new engine feature
or a substitute for native projection validation. Original D3D9 raster
conventions still require comparison.

The existing solid schema admits positive extents, not a general
zero-thickness grid surface. The separate mesh recipe catalogue and the
film material definition must not be presumed to support the behavior
merely because geometry, materials and lights are named in them.
The existing film shading uses point-like light evaluation; its bloom
controls do not establish original AO or the complete original screen mask.
These are capability gaps to investigate with executable target tests.
Do not add functionality unless a demonstrated gap requires it.

## Reproduce / qualification

From a full checkout containing the pinned reference:

```sh
node --test tools/nw20/inspect_reference.test.mjs tools/nw20/pilot_reference.test.mjs tools/nw20/timeline.test.mjs
node tools/nw20/pilot_reference.mjs --report
node tools/nw20/pilot_reference.mjs --camera
node tools/nw20/timeline.mjs
python -m pytest -q tests/test_nw13_nw20_camera.py
```

Pure reference extraction/binding and numerical pilot checks were executed
on the original bytes in the development tool environment. The schedule
report is constructed from the extracted original Clip records and includes
a regeneration test; the standalone test suite, existing Python compiler
test and native/RTX validation have not been executed in a complete
checkout by this environment. No independent reviewer approval is claimed.
The synthetic camera test object is not the pilot scene.

The next safe implementation gate is a native-compatible pilot that can
preserve the surface/coverage witness, followed by isolated lighting,
depth and compositing evidence and original-player captures. No full pilot
or production render, music reconstruction, or complete graph coverage
claim has been made. Keep the PR draft until these are addressed.
