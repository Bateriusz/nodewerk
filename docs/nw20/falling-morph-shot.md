# NW-20 c_pre_f: the second tessellated-grid composition

This is an isolated source-derived visual checkpoint, not a finished production
or an original-player/physical acceptance result.

| Property | Pinned source | Ordinary Nodewerk representation |
| --- | --- | --- |
| Cue | Clip `p10/s032`, line 5, beats [192,224) | 48 kHz ticks [3,949,723,4,608,011), rebased to [0,658,288) for this candidate only |
| Geometry | `p06/s047`, Add `s043`, 32 centered layers `s044`, two-sided 64×64 Grid `s048`, one 90° X turn `s046` | Two 24-unit tessellated sheet stacks in Y/Z, spacing 1; conservative box proxies only; no third axis |
| UV vs positions | `p06/s049` TransformEx mode 0x33 reads and writes UV0, uniform 1.3299999237 | Fold UV scale into the existing Matrix0 sampler; leave positions and the count/order unchanged |
| Displacement | `p10/s034` through `s036`/R32F `s035` to Perlin `s033`; active `s062` | Same two-winding, tessellated vertex path, animated UV turns (.125t,.25t), gain 24(1−t²), bounded for the entire interval |
| Coverage and tint | ModSlice `p10/s042`, SphereSlicer `s050` flags 14, separate Tex2D `s061` to Perlin `s044` | Contract centers by (1−t) after the x harmonic; independent texture amplitude −.5(1−t), reciprocal potential, fixed lower cutoff, upper widens by .1, tint strictly follows the upper edge |
| Camera | `p10/s037`: yaw .5−t; distance 6−t; zoom ~1.072 | Ordinary mode-2 equivalent camera track on native axes, from decoded 48 kHz samples, near .125, far 1,024 |
| Lighting/post | `p10/s064`/ `s054`, inward sky `s056` through `s057`, SSAO `s060` then Bloom `s065` | Own source-decoded light/fog/black sky and existing SSAO/screen-Bloom implementation; not copied visually from c_pre_c |

The two source textures are **separate** inputs, independently verified against
their own serialized conversion, parameters and sampler records. Their active
records match the corresponding c_pre_c record words, so they reuse the same
two deterministic procedural generators rather than adding an asset or using
the displacement map as coverage. At the same X/Z point on the grid, the front
and back use separate displacements whose envelopes contract to zero. A sampled masked ray
skips eight closer layer crossings instead of treating its proxy or nearest
uncovered surface as opaque.

The new operator controls are opt-in. The falling displacement bound uses
the worst case over the whole admitted time domain, not the current tick. The material uses a
fixed lower bound, a rounded upper slope per exact action tick, and a
noncollapsed strict tint band moving with that upper edge. CPU, Common and
Inline lower the corresponding operations through the same film architecture.
The work envelope charges both sides, both triangles, all layers, and all
potentially-crossed tessellation cells for the new controls. No runtime format,
buffer ABI, work limit, existing mesh/layer order, or older shot is replaced.
The authored clip samples the ideal Q16 source clip time; rounding the
non-presented terminal endpoint to 1 changes the affine interpolation by
under 1.5e-6 in normalized clip time. This does not move any timeline cut.

Reproduce from the pinned reference submodule with Node.js:

```sh
node tools/nw20/morph_shot.mjs . c_pre_f
node --test tools/nw20/inspect_reference.test.mjs tools/nw20/pilot_reference.test.mjs tools/nw20/timeline.test.mjs
python -m pytest -q tests/test_nw13_analytic_surfaces.py
```

Native CI uses the normal derived target `nw20.c_pre_f`. The isolated artifact now uses the [procedural score excerpt](score.md) for its source cue. No original
Ogg, other media, or legacy executable/code is shipped by this checkpoint.
This does not qualify whole-demo timing, optical parity, playback on
Windows/Ada, or perceived equivalence. The original source production is
Farbrausch, fr-062: the cube (2009), chaos, paniq, fiver2, ryg and kb.
The source-derived authored data in this checkpoint is CC BY-SA 3.0, using
the [pinned source and license](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube).
