# Regular-grid reconstruction checkpoint

Reference: pinned original Farbrausch WZ4 project, not NW-19. The complete static
clip dependency inventory and the authored-control checks are in
[regular-grid-semantics.json](regular-grid-semantics.json). The pinned
[generator](../../tools/nw20/regular_grid_shots.mjs) verifies the relevant
record types, edges, source scripts, material flags and geometry premises,
then writes editable native authoring inputs. No original player wrapper or
historical script interpreter is used at runtime.

| Shot | Original beats | Visible geometry | Control |
|---|---|---|---|
| c_intro (background only) | 0–32 | 96 sheets + 6 outer + 6 inward sky faces | reciprocal-radius frac; animated clip/tint phase; exponential-ease camera |
| c_pre_aa | 32–48 | 96 sheets + 6 outer faces; no sky mesh | distance-based frac; bias 1.9 × source-local time; orbit camera |
| c_pre_ab | 48–64 | validated pilot, unchanged authored input | reciprocal-radius frac; decreasing bias |
| c_pre_b | 64–96 | 96 sheets + 6 outer + 6 sky faces, rotating scaled grid | moving reciprocal sum, sine, distance fog, additive Bloom |

The original loader supplies the runtime field parameters from ModSlice.
For c_pre_aa, flags 14 select environment + reciprocal-of-potential + frac.
For the single nonzero source centered at the origin this reduces away from
the singularity to frac(0.15000000596 × radius + 1.9 × time). The local time
is remapped by the Clip to [0, 0.8289999961853027], not [0,1]. In particular
the first visible positive-X transverse intersection at the start is 1.5
units, not the pilot's 9.5. Lambert's three enabled lobes have the same
diffuse response as the pilot's Phong without specular. All light controls,
SSAO parameters and Bloom color/gain are read from this shot's records.

For c_intro, the single reciprocal-radius field uses source amplitude ×
source strength. The clip phase is -0.32 - 0.06 × sin(pi ×
clamp((expease(time,3)-0.5)×2,0,1)); tint shifts with it. The source spline
binds cs, but the camera is mode 2 and neither active expression consumes cs.
The camera travels from distance 75 toward 5 with the original orbit.
No SSAO operator is reachable here: the existing screen ABI runs an explicitly
disabled AO pass and identity filter. The opening titles are separate overlays,
not yet implemented.

For c_pre_b, source flags 5 select the sine of the environment potential
rather than frac. Three moving nonzero centers and the original fourth
zero-strength center are retained; each has its original strength and
harmonic motion. At coincident centers the undefined division is rejected.
The source transform is scale 0.36, one turn around X and translation
along reflected X. Existing linear native tracks drive these transforms
and the look-at camera. The exclusive rounded end tick is extrapolated
to maintain the exact affine clock on all active samples. Distance fog
uses the original (2q-q²) density with q=(distance-near)/range clamped
to [0,1], applied before color clamping. The original additive Bloom
composition and 16-sample AO are selected. Five sampled times have
independent source-expression field witnesses.

Source evidence: [SphereSlicer](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/fr062_ops.ops#L79-L118),
[ExpEase and script dispatch](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/wz4lib/script.cpp#L19-L32),
[Camera/Clip/Spline](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_demo2nodes.cpp),
[Lambert](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_modmtrlmod.cpp#L167-L203)
and [Bloom](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/tron_shader.asc#L445-L495).

## Reusable changes and checks

* Analytic surfaces admit distance or reciprocal-distance potentials, and a
  strict editable tick-key interval-offset track (applies equally to clip
  and tint). The original branch remains the default. The binary-search work
  is accounted for in the existing per-pixel budget. Negative fractional
  interval endpoints preserve the source comparison rather than silently
  moving the tint. Singular samples retain the existing explicit rejection.
* Screen Bloom accepts finite positive gain above unity and performs the
  existing screen composition before final clamping; AO can explicitly be
  absent. The moving field and fog also use the existing surface and screen path.
  No new shot needs a different renderer, package ABI or BVH.
* The generator executed on the pinned original bytes. Source math versus
  authored camera checked on every integer sample, using ideal source clock
  and a float32 output estimate: max position error <0.001 world units.
  The adaptive opening phase track has 281 keys and verified max error
  below 1e-6 on the sample lattice. These checks are not a D3D9 raster or
  HLSL execution proof.
* Regeneration is included in the already-run pilot Node suite; portable
  graph, ray witness, screen and malformed-track tests are registered.
  The current environment does not run a full local Nodewerk checkout or
  DXC; hosted CI and owner captures must qualify the published revision.

## Delivery / next gaps

The three new manifests are isolated authoring checkpoints, not additional
final deliverable demos. Each is registered with the existing native CI
planner, as required for production-v1 inputs. The pilot remains registered
as a native regression. Consolidate the interim targets when the integrated
production replaces them; do not bypass the registration gate. They can be exported through the same
derived-graph route used for c_pre_ab; integrate into one production after
the required shot controls are implemented. The original 15 clips share
regular-grid, morph-grid, splitter and texture subgraphs. The next visual
family c_pre_c requires the original morph-grid and deformation semantics.
Later shots require additional source-specific analysis. No placeholder scenes or copied pilot visuals are used. The
full timeline, opening/ending text, soundtrack and native integration remain
open. Known SSAO/blur sampling differences from the pilot remain disclosed.

## c_pre_c deformation checkpoint (beats 96–128)

The source-space vertex evaluator in `tools/nw20/morph_grid.mjs` follows
the separate displacement branch from the material through Tex2D and the
explicit R32F conversion to Perlin record p10/s000. Its 256 × 256 red
float texture was compared across all 65,536 texels with an offline build
of the pinned GenBitmap::Perlin row kernel, SSE2 color interpolation and
MakeTexture2 R32F conversion. The regression pins the little-endian float
buffer SHA-256. The slicer's Perlin source p10/s011 is a separate input.

The base mesh has three oriented stacks of 32 sheets, 64 × 64 quads per
side and separate front/back vertices. At normalized clip time t the
vertex shader uses the rotated Matrix0 UV and displaces along the original
vertex normal by (sample.r − 0.5) × 24t². Flipping the back-side vertices
also changes the correspondence between spatial positions and UVs.
The evaluator exposes indexed quads and source-space vertex positions for
offline authoring. Production integration still requires rendering the
deformed primitives, evaluating the textured slicer at intersections,
and applying the scene camera, lights and screen chain. The count of
native shots is still four.

### Native c_pre_c shot

The fifth isolated shot now imports from `productions/nw20/c_pre_c.*.json`
through the existing derived graph and native export path. Regenerate its
four inputs with `node tools/nw20/morph_shot.mjs` from the repository root.
Common and inline DXR share the tessellated sheet intersection and the
existing conservative instance bounds. Rays traverse cells in the projected
grid. Each of the two triangles has an affine height and is repeated at
the authored spacing, allowing candidate layers to be selected by their
range within that cell. Shading preserves the source vertex normals.
The second Perlin uses the implicit ARGB8888 conversion (texture quality
zero), model XY coordinates, and a negative time-varying contribution
before fractional coverage. Its 65,536 red bytes match the pinned original
Perlin kernel and bitmap conversion. Both texture paths use wrapped bilinear
level-zero sampling; historical pixel-stage mip selection remains unverified.
The shot includes the source orbit, two lights, distance fog, SSAO and
screen Bloom. Original-player matched frames and native Ada captures for
this shot remain pending.

The pinned source directory contains paniq's stereo Vorbis master
`sopho (edited).ogg` (44,100 Hz, 215.968413 seconds), referenced directly
by the original project. Its SHA-256 is
`cb4e8d108d9c4722140bb9edf5efe7c5d3c6936798c114feb463e348d2aba8d7`.
The original directory's CC BY-SA 3.0 attribution covers music and data.
No instrument sequence is present there. Isolated shots now use [cue-aligned procedural music](score.md).
