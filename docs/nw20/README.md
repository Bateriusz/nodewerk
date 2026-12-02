# NW-20 — reference-first reconstruction

Status: original-reference extraction, detailed pilot semantic witnesses, full
serialized clip schedule and initial native camera authoring input. **Not a
completed recreation, a render result, or an approval.** See the current
[checkpoint 2 mapping and evidence](pilot-semantics.md), [timeline](timeline.json),
and [camera input](pilot-camera.json). The original checkpoint 1 analysis below
is retained for context; checkpoint 2 supersedes its provisional camera and
light mapping and corrects the Camera input slot.

## Current reconstruction checkpoint

The pilot `c_pre_ab` at revision `5aa306fa3165f7e6c776d16530c1f2ddecb68d2b` passed physical fixed-tick Common/DXR comparison on Ada (eight captures, including a repeat). See [Common evidence](https://github.com/Bateriusz/nodewerk/pull/68#issuecomment-7338009174) and [DXR evidence](https://github.com/Bateriusz/nodewerk/pull/68#issuecomment-7338091610). This is not a new native qualification of subsequent revisions.

Three more authored shots, the opening background `c_intro`, `c_pre_aa` and `c_pre_b`, now use the same analytic grid geometry, with their own source-derived field, camera, light and screen controls. The latter uses moving potential centers, animated native transforms, distance fog and additive Bloom. The opening overlays and full-film playback are pending. See [regular-grid checkpoint](regular-grid-shots.md).

The separate tessellated compositions are `c_pre_c` and
[`c_pre_f`](falling-morph-shot.md). The latter reuses the established
displacement pipeline with its own source-derived UV transform, falling displacement,
widening coverage aperture, camera and pass parameters.

[`c_pre_d`](seeded-partition-shot.md) is the first isolated seeded partition
shot. It follows the original full pitch orbit and ordered Bloom, SSAO and DoF.

All fifteen primary cues now have individual 1080p production manifests and
cue-aligned excerpts of the accepted score. The last eight are `c_pre_e`,
`c_break`, `c_post_aa`, `c_post_ab`, `c_post_c`, `c_post_d`, `c_post_e`
and `c_outro` (source store `; outro`). Their authoring inputs can be
regenerated with `node tools/nw20/late_shot.mjs <name>` from the pinned
reference checkout. The camera up vector in `c_post_d` is sampled over 512
short arcs; high-resolution cellular masks use a 256-square filtered mip.
The first four of these shots declare higher per-shot work budgets for their
partition or displacement traversal.

The [assembly inputs](score.md) bind all fifteen visual graphs to the continuous
score. The eight source overlays, visible Nodewerk credit, single-player assembly,
and aligned native A/V verification are pending.

## Baseline and evidence

Fresh branch from the merged NW-18 main revision
[`80db0278eb7389176d3695ad56f654f54fd3206d`](https://github.com/Bateriusz/nodewerk/commit/80db0278eb7389176d3695ad56f654f54fd3206d),
tree `d85d338032c1ffd7286106551dd9d1802f1ff009`. No NW-19 commit is an
implementation baseline; its graph, features and patches are not incorporated.
The original reference is Farbrausch fr_public at
[`8c8f82c2ae01133370e649bbc05916e7aceecadd`](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube).

[inspect_reference.mjs](../../tools/nw20/inspect_reference.mjs) independently
reads the original serialized WZ4 documents, using the existing main declaration
catalogue and the original format/connection contracts. It does not execute
legacy code, scripts, plugins or shaders. Its source is new and isolated from
the runtime. It does not generalize to every WZ4 version or arbitrary tree and
external-include projects. In particular the static resolver is not the original
builder: implicit type conversions, calls/loops, script execution and dynamic
render-pass behavior require further source/behavior checks. The absence of
unresolved explicit bindings does not establish full semantic equivalence.

The source of the byte format is [doc.cpp](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/wz4lib/doc.cpp#L1813)
(operator serialization, document serialization, stack connection)
and [build.cpp](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/wz4lib/build.cpp#L116)
(input selection). [The baseline operator roadmap](../operator-roadmap.md)
already requires semantics at output boundaries rather than a legacy port.

[reference-inspection.json](reference-inspection.json) was generated using the
actual original binary contents fetched at the pinned revision, not the NW-19
inventory or generated production. The pure inspection, report and verification
functions were executed on both original files; six malformed-input controls
(truncation, invalid first header and appended bytes, for each file) were
rejected. The full standalone Node CLI and node:test wrapper have not yet been
run in a complete checkout. No original player, native package, Windows build,
RTX run or independent reviewer approval is claimed.

Reproduce from a checkout with the pinned reference submodule present
(Node.js 18+ for the reference tools only; no npm or production dependency):

```sh
node tools/nw20/inspect_reference.mjs > /tmp/nw20-reference.json
node --test tools/nw20/inspect_reference.test.mjs tools/nw20/pilot_reference.test.mjs tools/nw20/timeline.test.mjs
```

The CLI verifies the Git blob identities of both source documents and the
existing catalogue before reading them. The full raw records, ordered static
edge map, stores and closure are accessible through the exported readWz4,
readPinned and bindStatic functions; the small checked-in report summarizes
the complete document and enumerates the pilot closure. Do not commit the
original binary media or raw script/asset dumps as production data.

Affected PRs and comprehensive CI runs execute the same three Node suites
inside the Linux portable job. They reuse its existing pinned Farbrausch
checkout and read only the two original WZ4 blobs; no player, original
media bundle, extra reference clone or Windows benchmark is required.

## Stage 1 — actual original graph

| Document | Placed records | Pages | With embedded defaults |
| --- | ---: | ---: | ---: |
| fr-062_party.wz4 | 883 | 16 | 899 |
| fr-062_texts_kb.wz4 | 37 | 1 | 46 |

The main document has root `p05/s018`, 395 statically reachable records in the
admitted resolver, 504 beats and a Q16 beat frequency of 152917. The text
document has no store named root. These are structural observations, not
operator coverage or runtime execution results. No NW-19 feature is inferred
from the inventory.

## Stage 2 — pilot scene c_pre_ab

Choose this pilot because it connects a shared geometry family, animated
material visibility, camera motion and image-space effects; this is a
deliberate engineering choice rather than a requirement inherited from NW-19.
It is the original store `p09/s015`, 48–64 beats (approximately 20.57–27.43 s).
Its static closure has 29 records. The ordered edges are in the report.

### Geometry: do not confuse surface aggregation with solid CSG

From the decoded record data and
[Wz4Mesh Grid](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_mesh_ops.ops#L208),
[Multiply](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_mesh_ops.ops#L1000)
and [Cube](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_mesh_ops.ops#L315):

- `p06/s019`: a 1 by 1 double-sided square grid, size 32.875.
- `p06/s022`: 32 centered repetitions with translation (0,1,0), identity
  scale and rotation. The source contracts give plane centers at offsets
  -15.5 through +15.5 on the repetition axis.
- `p06/s023, p06/s024, p06/s020`: the original stack and two transforms
  (quarter turns around X and Z respectively), merged with the 33-unit
  cube `p06/s032` by `p06/s021` Add. Inspect the ordered four inputs,
  not just the presence of a grid. The grids represent surfaces, not
  boxes of an arbitrary thickness nor a clipped ellipsoid.
- `p06/s031` sky is a separately loaded inverted cube with a flat material,
  1024 units per side. It is not automatically equivalent to a constant
  background color.

The pilot should preserve this surface geometry and its consumer-visible
positions/normals/material bindings. Verify the actual generated geometry,
including coordinate/rotation conversion, before choosing a representation.

### Controls and field

The pinned
[SphereSlicer/ModSlice declarations and shader](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/fr062_ops.ops)
and [ModSlice simulation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/fr062.cpp#L22)
explain why the stored SphereSlicer defaults are not the effective parameters.
Its flag word is 6: fractional waveform and environment-sourced parameters.
The sibling ModSlice supplies one nonzero source at the origin (strength 1),
amplitude approximately 15.025, visible start .08, visible width .105 and
color width .02. The stored bias 3.42 is replaced by the script. Its color
start is tied to the upper clipping edge, minus the color width.
The original [Clip simulation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_demo2nodes.cpp#L947)
maps beats [48,64) to local time u in [0,1).

For nonsingular world points and this specific clip, the source-derived
mathematical witness is fractional part of 15.025/r + 0.5 - 0.5*u;
retain the decoded float32 constants rather than the rounded display values.
Coverage is the closed visible interval; tint is an independently tested
open interval near its upper edge. This does not claim exact D3D9 float
execution. The source expression is singular at the origin; the reference
tool reports that explicitly, not an invented core or strength clamp.

At the same world point (5,0,0), within the same cut:

| Beat | Local time | Field (approx.) | Visible | Tinted |
| ---: | ---: | ---: | --- | --- |
| 48 | 0 | .505 | no | no |
| 56 | .5 | .255 | no | no |
| 58.4 | .65 | .180 | yes | yes |
| 60 | .75 | .130 | yes | no |
| 64 | — | — | inactive | — |

These controls give discriminating tests for a target graph once one exists.
Matching the cut schedule alone would not satisfy them.

### Camera, lighting and postprocessing

The source [Camera declaration](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_demo2_ops.ops#L177)
defines explicit field offsets and
[simulation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_demo2nodes.cpp#L31)
uses mode 2 to place the camera relative to the target and rotation. The
decoded clip script changes distance nonlinearly from 17.5 toward 5,
target X from 0 toward -2, and applies separate X/Y rotation changes in
turns. The report evaluates these control curves; full view/projection
and handedness equivalence is still unverified.

The actual branch is Camera -> Bloom -> SSAO -> Render; Render consumes
ModSlice, light environment, light, transformed regular-grid material,
and sky. Phong and SphereSlicer are composed in the material. The
parameter values, pass semantics, lighting and postprocessing still need
independent analysis and source/player comparison. Do not replace AO with
shadows or a glow operator with another merely because names are similar.

## Baseline mapping decisions — preliminary, no engine changes yet

The following are proposed experiments, not new requirements or claims of
coverage. Derive the target using the actual NW-18 interfaces.

| Source behavior | Existing baseline path | Decision / next proof |
| --- | --- | --- |
| Shared scene and exact cuts | [film scene/timeline](../nw13-procedural-film.md#5-scene-animation-cameras-and-transport), typed scene/camera tracks | Reuse the timeline and independently check the source clock and local time. |
| Double-sided repeated planar surfaces, ordered aggregation and inverted sky | [bounded solid geometry and separate mesh recipes](../nw13-procedural-film.md#4-geometry-vocabulary) | First test whether the existing film/mesh paths actually preserve these surface semantics. A finite-thickness SDF or CSG union is not presumed equivalent. If missing, justify the smallest suitable reusable change from the original behavior. |
| Spatial and time-varying coverage/color | [NW-18 material definition](https://github.com/Bateriusz/nodewerk/blob/80db0278eb7389176d3695ad56f654f54fd3206d/tools/nw13_scene.py#L205-L213), [surface response contract](../nw13-procedural-film.md#6-common-rendering-and-inline-ray-queries) | Existing material fields describe static color, roughness, metallic, specular and emission. No equivalent dynamic field control is established by that interface. Confirm a realizable composition or demonstrate the gap with the pilot witnesses before adding anything. |
| Camera script and projection | [TypedTrack / CameraShot](https://github.com/Bateriusz/nodewerk/blob/80db0278eb7389176d3695ad56f654f54fd3206d/tools/nw13_scene.py#L159-L243) | Existing position/target tracks are plausible; verify conversion, projection and samples against the actual source curve. Do not replace camera motion with object rotation. |
| Bloom, AO and lighting | Existing film shading and postprocessing | Inspect effective parameters and compare isolated/full outputs. No equivalence or need for a particular new effect has yet been established. |
| Music and synchronization | [Existing procedural audio](../procedural-audio.md) and shared sample clock | Original Ogg is the reference. Separate rhythm/arrangement/timbre analysis and synthesis experiments remain pending; do not assume new audio functionality or copy NW-19's score. |

## Ordered next stages and readiness

- **Stage 1:** static original document extraction implemented and checked
  on the pinned original bytes; effective runtime dependencies and text
  chains still require checks.
- **Stage 2:** all 29 pilot records accounted for in the updated mapping;
  source-derived surface, coverage, camera and material/light/pass controls
  recorded. Full original-player behavior and independent review remain open.
- **Stage 3:** initial existing-format camera authoring fragment and compiler
  regression added. The pilot geometry/material/rendering and native comparison
  remain open; justify only demonstrated gaps.
- **Stage 4:** extend verified compositions to remaining scene families,
  independently analyze/reconstruct music and text.
- **Stage 5:** build complete standalone production, run existing regressions
  and exact CI, compare full playback and obtain owner acceptance.

Do not mark NW-20 complete or merge this checkpoint. The remaining rendering,
production authoring and qualification stages are not implemented. Work now
continues on draft PR #66 from the exact published PR #68 snapshot. The
previous NW-19 work remains in its first-parent history, not in the active
implementation baseline; main and the original PR #68 are unchanged.

## Provenance

Original production: fr-062: the cube, Farbrausch (the ultimate meeting 2009);
credits include chaos, paniq, fiver2, ryg and kb. Source project/music/data
are subject to [the original CC BY-SA 3.0 license](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube/LICENSE).
The derived reference-specific analysis/report is provided under CC BY-SA
3.0 with the original attribution. Independently authored inspection code
remains subject to the Nodewerk repository license; no original player,
font, texture or music data is bundled by this checkpoint.
