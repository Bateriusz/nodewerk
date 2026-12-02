# NW-19 visual fidelity: source and scene witnesses

Matching the 15 cuts is not evidence that the scene between cuts matches. This
checkpoint separates **exact input identity and dependency topology**, **a
bounded mathematical interpretation of selected original behavior**, and
**visual/native equivalence, which remains unverified**. The first two implemented
visual slices are `lattice_b` and `tilt`; the same score, title sequence and
sample clock continue to feed the ordinary production pipeline.

## Reproduce the comparison

At reference commit
[`8c8f82c2`](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube),
obtain the original party WZ4 from the pinned submodule (or pass the exact file
separately). The tool verifies its bytes and the pinned operator catalogue.
From the Nodewerk repository root:

```sh
python tools/nw19/fidelity.py --reference references/farbrausch/fr_public/altona_wz4/demos/the_cube/fr-062_party.wz4 --check
```

With the same inputs, omit `--check` to regenerate the checked-in
[`fidelity-semantics.v1.json`](fidelity-semantics.v1.json). Alternatively pass
`--output <path>`; the tool writes canonical LF bytes directly on all shells.
No WZ4, original script text, spline values, image, original soundtrack, font,
video, or binary is included in the projection. The reference production and
its assets are credited to Farbrausch, with their
[original CC BY-SA 3.0 notice](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube/LICENSE).

In the projection, `clips` carries a root, ordered dependency closure, the
selected writer/slicer/camera, the connected samplers and outer-to-inner
post-processing nodes, 3 interior samples each, and a cross-link to the
current authored scene. `records` holds 346 distinct nodes reachable from
these **visual** roots, including explicit named/default/variadic edge
identities; the full playback-root inventory has a different scope. The 214
typed records list decoded selected members with declared source line,
serialized word offset and wire type. Unprojected members are counted, not
guessed. Static material defaults are distinct from the frame-effective
ModSlice parameters. The interpreted subset resets to base on each witness,
processes active expressions in order, and reports missing inputs. It does
not execute upstream scripts or require any Nodewerk runtime change.

- All 15 gates match the authored sample-clock boundaries. The nonunit
  `lattice_a`, `return` and `fractured_return` child intervals stay affine
  and signed. Reconstructing the script clock as a clamped [0,1] would change
  their in-shot behavior.
- Even with identical cuts, signed potential,
  reciprocal, amplitude/bias, texture, remap, inversion, independent tint,
  and inclusive coverage are separately observable. The script projection
  covers stored values and its explicitly admitted arithmetic. It does not
  pretend to evaluate missing textures or singular points. `cavern`'s
  texture-amplitude spline is unknown here.
- The perspective witness covers observed fixed, Euler and target modes
  at 16:9 prior to external camera composition. `fractured_path` and
  `cavern` retain their actual mode-3 bindings: `cs` resolves to `p11/s030` from
  `p11/s019`; `sc` resolves to `p12/s075` from `p12/s029`. The
  separate Cavern writer `p12/s024` calls `fx` from `p12/s003`
  for texture amplitude. These are explicit non-port symbol edges with
  consumer slots, verified ancestor paths and provider row identities,
  not globally matched names. Spline values are not evaluated.
  Fields and poses below are mathematical witnesses, not original FP32
  instruction traces. The partial SSAO/DOF/Bloom rows are dependency and
  parameter evidence, not implementations of the original kernels.

## First implementation slice: `lattice_b`

At tick **1,080,000** (22.5 s; source child time roughly .28124), the source
graph selects three orthogonal centered families of 32 planes plus six
cube faces. The previous Nodewerk graph used three 13-box repeat families
clipped by ellipsoids, with auxiliary geometry and a 44° vertical view.
The editable reconstruction instead uses the original layer spacing, scalar
field, one-way tint window, moving bias, and a 67.38014° nominal lens with
a sampled position/target path. It reflects X, then translates by the shot
cell: the source `cross(up,forward)` and the film
`cross(forward,up)` use opposite camera handedness. Copying XYZ without
this reflection mirrored the characteristic opening.

Each grid sheet is still a thin solid (±.003 units) rather than the
original zero-thickness mesh. Three repeat families are source intervals
centered at −15.5 through +15.5; their center planes remain far from the
finite source core. The separately modeled source cube is not rendered as
a solid inward wall: the singlesided material culls its outward faces
from within the playback rig. Every baked eye and its entire near plane
stay inside the cube, including between linear camera keys. The exact
outside geometry remains in the source projection. The original black
sky is a separate inverted cube, not the colored outer strata.

The source center ray intersects 55 bounded geometric panels **before**
culling and shading; seven pass the field. Its first such candidate is at
Z=−7.5, radial ray distance about 6.64030, covered but not tinted. The
ordinary compiled film independently finds the corresponding front
surface within .005 units of that distance, consistent with the thin solid
and sampled camera. This does not certify every near-threshold or grazing
ray, or an exact visible pixel.

The fitted geometry alone made a flatter image. At the pinned source,
[`p09/s063`](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_modmtrl_ops.ops#L227-L325)
provides an unshadowed warm point light with linear distance fade, and a
directional light with different front, grazing and back colors.
The selected Phong flags enable these diffuse lobes, not specular. An
independent low-resolution geometric/lighting prediction showed the warm
central passage and surrounding layers before it went into the production.
The new named material response reuses the ordinary light gates and keeps
legacy inverse-square and shadowing for all other materials. It does not
replace the source AO, Bloom or actual raster pipeline.

### Paired preview controls (diagnostic, not acceptance)

The [creator preview ledger](kb-reference-preview.v1.json) brackets 22.5 s
with actual 22 s and 24 s reference samples. Neither is an exact 22.5 s
capture. Compared with the renderer-only R14 approximation at the same
nominal times, the reconstruction recovered the left opening at 22 s,
the warm layered surround and the more specific gold/cyan sheet motion.
The 24 s frame still differs in edge sharpness, exposure and exact
appearance.

One reduced CPU comparison against the public storyboard (96×54, reference
area-downsampled; display RGB8 RMS **lower is closer**, not a fidelity
percentage):

| Nominal time | Common valid comparison pixels | R14 | This slice |
|---|---:|---:|---:|
| 22 s | 5,184 | 80.284 | 57.679 |
| 24 s | 5,175 | 78.997 | 62.488 |

To reproduce the CPU sides, generate a separate preview document with
`author.authored(96,54)[author.BASE+".nwgraph"]` in each revision, open that
graph through `nw03_compiler.load_graph`, then use `nw13_film.FrameOracle`
at ticks 1,056,000 and 1,152,000. Round clamped RGB to 8 bits on each side.
Exclude the nine unresolved R14 preview pixels at 24 s from *both* sums
by their negative alpha. This preview contract does not resize or replace
any Full HD proof; native artifacts and physical acceptance remain separate.
Original storyboard frames and preview files are not included.

## Tilt source controls (not a rendering change)

The ordered source Render `p09/s042` binds `p09/s036` on environment 0
before drawing both the rotating carrier and inverted sky. The source
materials `p09/s041` and `p06/s027` both enable the radial fog feature.
Its serialized `FogFar` is an interval length (26.25), not an absolute
far plane: eye-distance fog starts at about 3.985, has 75% of its final
gain at the midpoint and saturates at gain about .938. The black
inward sky lies past saturation but before the camera far plane.
The recorded Lambert module selects the front, grazing and back
unshadowed diffuse color lobes.

The independently evaluated `tilt_source_audit` follows the complete
regular-grid stack and the active X rotation and X translation at
quarter, midpoint and three-quarter clip times. For example, at
quarter time world Z is the grid's local Y after the quarter turn. The
first covered center ray crosses local Y=5.5 at eye-distance about
6.43256; the field phase is about .68576, not tinted, and the fog gain
is about .16676. At three-quarter time the nearer accepted surface is
still before the fog start. These are geometric, field and atmosphere
discriminators, not the original post-processed image. The carrier
panels have paired sides; only the outer singly sided cube faces cull
from the witnessed inside camera. None of these source controls
changes the shipped recipe or proves it equivalent.

## Second implementation slice: `tilt`

The `p09/s030` clip still owns beats **[64, 96)**, exact ticks
**[1,316,574, 1,974,861)**. Its source target camera (`p09/s038`) and the
one-turn / one-unit carrier motion (`p09/s033`) replace the former orbit
and bent ellipsoid layers. Three centered repeat families of 32 thin
panels follow the two-sided `p06/s018` carrier, reflected in X into the
existing world cell. The positive half-thickness .00025 is a solid
approximation to a zero-thickness sheet, not a smaller tracing epsilon.
The authored near-frustum remains entirely inside the outward box, whose
original one-sided faces cull. The separate inward black sky is beyond
saturated fog distance, so the shot models it as a fogged miss, not as a
new solid occluder. See the typed source audit for the original topology.

The three moving centers (`p09/s034`), sine clip and distinct red tint
(`p09/s044`), and the dominant unshadowed front/grazing/back light
(`p09/s043`, `p09/s066`) use existing Nodewerk material/track operators.
The two authored light windows are retained; the original second light is
visually zero. The same cut alone selects the source-derived radial fog
(`p09/s036`), direct-linear transfer, and additive cyan half-resolution
bloom approximation (`p09/s010`, RGB highlight `#a7a7a7`, gain 5.328).
See [the ordinary film control contracts](surface-material.md). The optional
per-group mask preparation is enabled to fit the same existing work cap.
No renderer code, trace limit, proof tolerance, clock, title or score was
changed by this slice. Integer track periods, finite cores, solid sheet
thickness, fogged miss and quantized bloom are explicit approximations.
Original screen-space AO (`p09/s037`, before Bloom) is **not implemented**.
No original media or code is included. The four former Tilt watchdog crops also
retain a standalone fixture of the previous bent/CSG geometry and camera;
checking the new shot does not replace those original renderer witnesses. The
portable watchdog keeps the remaining live non-Tilt cases and uses a focused
96×54 authored preview to verify active Tilt cyan and inactive cut boundaries.
The ordinary native production proof independently keeps its Full HD raster,
all 32 ticks, and the same strict crop reader.

### Paired diagnostics, not acceptance

The regular carrier and camera were assessed separately from lighting. At
seven nominal seconds (28, 30, 32, 34, 36, 38, 40), 77 predeclared viewport
rays per time were tested against independently decoded source planes and
coverage. Correct hit/miss improved from **385/539** to **539/539**; the
original scene approximation matched none of 520 accepted first surfaces
by family and within .05 scene units, while the new model matched
**520/520**. Candidate median point differences across the seven groups
were .000109–.000127 scene units. These selected ray results are not a
whole-frame or device-parity proof.

The creator's nominal 320×180 storyboard cells were area-downsampled to
96×54; the CPU sides use independently reimported graphs at the same
preview raster. The creator file metadata says 215.033 s and the original
clock says 216.000479 s. A **comparison-only** +0.967479 s duration-gap
hypothesis registers the characteristic moving cyan apertures; it is not
verified trim metadata or an authored retime. With RGB8 RMS (lower is
closer, not a fidelity percentage):

| Creator nominal s | Nominal old / this slice | Duration-gap old / this slice | Duration-gap this slice without cyan bloom |
| ---: | ---: | ---: | ---: |
| 28 | 69.969 / 51.348 | 72.764 / 39.378 | 39.378 |
| 30 | 70.727 / 59.796 | 67.602 / 38.608 | 41.989 |
| 32 | 100.115 / 73.042 | 105.789 / 35.230 | 40.651 |
| 34 | 83.897 / 58.703 | 84.181 / 37.502 | 41.385 |
| 36 | 53.369 / 51.730 | 51.299 / 41.765 | 41.765 |
| 38 | 46.895 / 52.282 | 49.219 / 41.409 | 41.409 |
| 40 | 47.171 / 57.818 | 58.477 / 41.139 | 43.547 |

Only jointly opaque pixels are compared (5,184 each except 5,175 at
nominal 30 and 34 s). The registered composite restores cyan glow around
visible layers at four controls; three other frames are bitwise unchanged
versus the same geometry/fog without bloom. Core cyan IoU is .814/.954/
.870/.587 at those four controls; it is not always higher than fog alone
because the post also lights the surrounding halo. The more legible
panel geometry and localized cyan aperture are real gains in these controls;
nominal 38/40 color error is worse and the source's soft depth occlusion and
nearby highlights are not reproduced. The comparison does not imply known
preview PTS, overall artistic equivalence, or native playback. No creator
frames, audio or source scripts are distributed.

To regenerate the CPU side, use `author.authored(96,54)` in each revision
and sample with `nw13_film.FrameOracle` at the nominal ticks (`48,000 * s`)
and the comparison-only ticks (`48,000 * s + 46,439`); remove only
`colored_bloom` from the `tilt` atmosphere row for the optical isolation.
The Full HD authored graph and existing native proof ticks are distinct
from these resized diagnostics. An exact native Common/Inline comparison
(including enabled mask preparation and both cut boundaries), full AV
playback and RTX acceptance remain open independently of this local work.

## Next verification and editing slices

1. Continue paired evidence for `lattice_b`: compare timing and view
   orientation independently of tone, then evaluate the remaining source
   AO and Bloom behavior without altering the preexisting R14 renderer
   witnesses. The moved lattice K inputs remain separately compiled
   fixtures with their original geometry and pose.
2. Apply the same trace to the remaining regular/half-grid, subdivided
   morph-grid and split carriers. Evaluate the remaining splines and
   independently distinguish texture coordinates, sampling/seed,
   displacement, shadow/focus/ambient occlusion and light paths. A missing
   sampler/spline or unmatched behavior stays an explicit gap.
3. On the exact qualified new artifact, use paired reference/output
   comparisons across all 15 shots, then the owner’s complete AV and
   performance validation on RTX. The renderer and separate historical
   WARP investigation are not closed by this report.
