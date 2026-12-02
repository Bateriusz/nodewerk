# NW-19 visual fidelity: source and scene witnesses

Matching the 15 cuts is not evidence that the scene between cuts matches. This
checkpoint separates **exact input identity and dependency topology**, **a
bounded mathematical interpretation of selected original behavior**, and
**visual/native equivalence, which remains unverified**. It does not change the
current Nodewerk production, score, title sequence, or renderer.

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
identities; the full playback-root inventory has a different scope. The 142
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

## First discriminating shot: `lattice_b`

At tick **1,080,000** (22.5 s; source child time roughly .28124), the source
graph selects three orthogonal centered families of 32 planes plus six
cube faces. The separate sky branch is not a geometric clamp. The selected
current compiled Nodewerk graph has three 13-box repeat families clipped by
ellipsoids, with auxiliary geometry. Those are different carrier
topologies independently of rendering errors.

The original source camera evaluates to distance 15.45461 and a vertical
field of view of 67.38014°, while the actual current film camera at this
tick has a 44° vertical field of view. The camera/body translations use
different coordinate systems; these are not world-unit comparisons.
The geometric source center ray intersects 55 bounded panels before culling,
lighting, sky or post; seven survive the source material field. Its
first such candidate lies on Z=−7.5, radial ray distance about 6.64030,
and is covered but not tinted. That candidate is an independent,
source-grounded witness, not a claim about the final pixel. The reference
field at this tick has one nonzero source and an independent upper tint
window, whereas the currently authored mask has four moving signed sources
and symmetric edge tint.

The existing [creator preview ledger](kb-reference-preview.v1.json) brackets
22.5 s with the available 22 s and 24 s reference preview frames. Neither is
an exact 22.5 s image. Until a paired render/capture at defined time, aspect
and exposure exists, use topology, analytic intermediates and these time
brackets to prioritize changes, not a single fidelity percentage.

## Next verification and editing slices

1. Reconstruct the verified regular-grid carrier, per-shot camera, and
   material for a first shot through the ordinary compiler/renderer, then
   compare source-grounded silhouettes, layer spacing and material coverage
   at multiple interior times. Preserve preexisting renderer witnesses as
   separate controls; do not silently repoint them at new geometry.
2. Apply the same trace to the remaining regular/half-grid, subdivided
   morph-grid and split carriers. Evaluate the remaining splines and
   independently distinguish texture coordinates, sampling/seed,
   displacement, shadow/focus/ambient occlusion and light paths. A missing
   sampler/spline or unmatched behavior stays an explicit gap.
3. On the exact qualified new artifact, use paired reference/output
   comparisons across all 15 shots, then the owner’s complete AV and
   performance validation on RTX. The renderer and separate historical
   WARP investigation are not closed by this report.
