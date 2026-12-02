# NW-19 visual fidelity: source and scene witnesses

Matching the 15 cuts is not evidence that the scene between cuts matches. This
checkpoint separates **exact input identity and dependency topology**, **a
bounded mathematical interpretation of selected original behavior**, and
**visual/native equivalence, which remains unverified**. The first implemented
visual slice is `lattice_b`; the same score, title sequence and sample clock
continue to feed the ordinary production pipeline.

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
identities; the full playback-root inventory has a different scope. The 187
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
