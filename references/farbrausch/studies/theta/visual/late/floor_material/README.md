# Generation 12 • live floor material (beats 448–512)

The preceding [floor study](../README.md) recovered the mesh, its fixed chart
and the four-brush square-wave texture. That isn't the final material.
[This source-derived operand](gen12-floor.material.json) recovers the *live*
texture transform and color: it animates both at every integer work sample.
It does not replace the remaining scene with a diagnostic background.

```sh
python references/farbrausch/studies/theta/visual/late/floor_material/floor_material.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k --tick 9396522
```

With no tick, the tool checks the original graph and the four control samples.
`--write new.json` regenerates the editable operand. The operand is an
authoring interchange, **not** a newly registered stock shader or a master cue.

* Original Scene Add 1813 receives the floor behind gate 1806; the
  separate MatHack at byte 213488 links `mat.BWSquareWaveFB2` and is
  also connected to that Add. It has no mesh. Its [ExecInputs][exec]
  evaluates the material link; the original single-pass
  [ENGU_OTHER update][material] copies animated slots 24–47 to the
  renderer. The inner floor gate is active only at [448,512).
* The animator's two store roots are followed independently; the loose
  arithmetic to their left does not feed them. Slot 40 gets global
  beat B, setting **SRT1's U translation**. With material word 4 equal
  to 0x2003 the sampler selects that matrix, UV0, wrap and anisotropic
  filtering. The unwrapped U is used before interpolation and addressing;
  don't reset it at 448 or replace it with a stationary UV chart.
* All four bytes of slot 28 get the ramp of the global beat times the
  source binary32 0.3, converted to a byte by the original clamp and
  truncation. The saved reddish color 0xff270700 is **not** the color
  during playback. It is not a blue or red lamp, and packed alpha does not
  set the blend factor.
* The static single material uses Color0 SET then TEX0 MUL, with depth
  test, no depth write and additive one/one blending. The floor is not
  opaque, alpha blended, lit by the Arrow light arrays, or a shadow caster.

**Independent surface controls.** Along the 0→2 diagonal at local
coordinate .75 on the first *actual* torus quad, the 512² wrapped
level-zero address and the dynamic tint alternate as follows:

| Absolute tick | Tint (all four bytes) | Center texel | Within the white rectangle? |
| ---: | ---: | ---: | :--- |
| 9396522 | 19 | 25,411 | yes |
| 9401739 | 38 | 153,411 | no |
| 9406956 | 57 | 281,411 | yes |
| 9412173 | 76 | 409,411 | no |

The tint resets to 0 on the immediately following sample, 9412174.
Each selected texture neighborhood has the same black/white membership
for ±2 texels in both axes. These are geometry/operand controls, **not**
output colors: depth visibility, anisotropic filter footprints, prior
scene RGB, target precision and the post chain matter. The current stock
retained renderer for this procedural torus requires scene owners that this
isolated layer does not possess. We have not added a fake sky, light, Dot
image or duplicate texture to qualify a renderer. No native observation,
new timeline coverage, physical display or sound is implied.

Adapted from [Farbrausch fr-038 Theta](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta). [Original credits and CC BY-SA 3.0 terms](../../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content).

[exec]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L645-L669
[material]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmaterial.cpp#L413-L469
