# Generation 9: two original city-block arches

This editable standalone study recovers **one pair of placed city arches** in
the original Event 36 [320,352) city block. Eighteen independent cube
segments rise and turn over: one arch grows along +Z, then the second copies
the same construction turned a quarter turn around Y. This is the original
`mesh.citybridge`, **not** the separate, larger `mesh.bridge2`. It extends
the geometry/assets available for the integration; it does not replace the
33-object Common city, add a master cue, or change the 352/609 coverage.

### Provenance

[Theta final 1.01][project] SHA256 `abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48`.
The original is an optional verifier input; no original binary or exported
vertex, texture or framebuffer payload is included.

* Page 15: Cube (125104) → MatLink (125456) → Multiply (125928) → Store
  (126472). Unit box with floor origin and original six-face UV strip;
  identity first; eight applications of +1/16 turn on X, +1.1960001 Y,
  +.038000003 Z. The original [Multiply implementation][multiply] accumulates
  transforms and has no UV progression in this mode. This is **not** a
  straight translation with independently rotating blocks.
* Loads at 127664/127588 → transforms 128364/128268 → Add 129104 →
  `mesh.cityblock` 129364: placements (−3,1,5), and (−19,1,21) with +¼ Y.
  Downstream original links via 132836/133672/134296 to `mesh.citycomp`,
  then 119092/119640/120424/121784/121848/121904/123060 to generation9 gate
  981. Those downstream block half-turn/city arrays, selection/other
  geometry, historical animated camera, overlays and occlusion by other
  assets **are not rendered** here.
* Material 47168 `mat.BWRectFB` is opaque, unlit SET TEX0, wrapped anisotropic
  UV0. Its only named input is static `tex.BWRect`, *not* a feedback target.
  The stock graph reuses the actual 1024-square, two-brush black/white border
  and centered 1.045 affine already recovered under [Gen5](../gen5/).
  The source texture and geometry are preserved; the detached stock v6
  material path uses two disabled lights and half ambient with multiply2,
  not a fake key/headlight. This is **not** exact unlit SET TEX0: half ambient
  is not an RGBA8 code. Interpolated samples and original raster output
  are not qualified. Exact combined unlit receiving is a separate engine gate.

### Reproduce

From repository root (the editable graph opens normally in Studio):

```sh
D=references/farbrausch/studies/theta/visual/gen9_citybridge
python tools/nodewerkc.py validate "$D/gen9-citybridge-inspection.nwgraph"
python -B "$D/citybridge.py" /path/to/theta_final.k
```

The graph's **inspection camera** sees both arches and is not the event's
source camera. The verifier checks 108 faces/216 triangles, 432 face corners
against independent affine powers (maximum Euclidean error <1e−6 source
units on this run), unchanged six-face wrapped UVs, actual material/brush
parameters, and distance to both endpoints. FHD geometric pixel probes
(segment numbers are zero-based in the two-arch assembly):

| Pixel | Nearest segment | Forward depth | Corresponding original level-zero texel |
|---|---:|---:|---|
| 1515,490 | 3 | 19.45746 | White rim |
| 1531,490 | 3 | 19.45746 | Black interior |
| 708,499 | 12 | 33.56162 | White rim |
| 714,509 | 12 | 33.82939 | Black interior |
| 960,525 | none | — | Gap between arches |

Deleting the corresponding arch removes each of its two hits. These are
geometry/UV/texture controls, not pixel readbacks. Stock lowering produced
64 source shader roles; no DXIL build, WARP, full-film render, sound or RTX
claim. Graph semantic digest
`sha256:v1:3de5ad920dfe05e0aa2322cf7532fb1ddc9d9551e9b526edd61151205c87b285`.

[project]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k
[multiply]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4091-L4156
