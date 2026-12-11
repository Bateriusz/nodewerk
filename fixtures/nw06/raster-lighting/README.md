# Editable raster lighting controls

These ordinary 64x48 graphs implement the concrete inputs from the
[reviewed NW-44 raster-lighting design](https://github.com/Bateriusz/nodewerk/issues/131#issuecomment-7612230472).
They are not enrolled production samples. See the
[operator recipe](../../../docs/nw06-raster-lighting.md).

| Graph | Purpose |
| --- | --- |
| `neutral-stock-point.nwgraph` | Existing v1 point route on a procedural box and white material |
| `neutral-directional.nwgraph` | Directional-only v2, no hidden point |
| `neutral-mixed.nwgraph` | Red point, blue directional diffuse, green directional ambient |
| `neutral-reversed.nwgraph` | Opposite emitted direction removes blue on the front face; point and ambient remain |
| `source-room-point.nwgraph` | Source-selected start004 room with the explicitly corrected world point position |
| `source-room-mixed.nwgraph` | Same room/point/materials/clock plus the source-derived directional light |
| `source-room-linked.nwgraph` | Mixed room with only the two output dimensions restored to Full HD for ordinary film admission |
| `bunt-prefix.nwgraph` | Exact unchanged opening source, retaining the room's authored master-clock origin |
| `source-room-film.nwgraph` | Ordinary linked Bunt/room film; room local tick 87270 remains master tick 261812 |

The linked parent uses the adjacent silent `room-clock.song.json`, an authored
timing fixture derived from the projection controls. Its unchanged Bunt prefix
occupies `[0,174542)` and the room `[174542,523625)`, retaining the room's actual
projection-clock origin. It adds no production soundtrack or shipping catalog
entry. The six native controls stay at 64x48; linked export uses the ordinary
Full HD film output. The room's Full HD sibling changes only its two dimensions.

The neutral graphs use a `(4,4,1)` box, zero subdivision iterations, identity
scene transform and one constant-white procedural material. The camera is
`(0,0,-2)`, point `(0,0,-1)`, range 16, red diffuse `.25`, amplitude 1. The
directional graph uses world emission +Z, blue diffuse `.5`, green ambient
`.125` and amplitude 1. Pixel centers `(27,21)`, `(33,24)` and `(35,26)` lie
inside flat front triangles with normal -Z. Before RGBA8 quantization their
point red is approximately `.2269059480`, `.2434016994`, `.2302050983`.
The mixed graph adds green `.125` and blue `.5`; reversed direction preserves
green and removes blue. These are bounded mathematical controls, not recorded
native results.

The two room graphs derive from `samples/candytron/start004.nwgraph` at
`f34a48da10bf7c118a6ff5a118e65a49961279cf`. Only output extent, point position,
and the mixed graph's explicit v2 light/consumer differ. The point position
`(3.407501220703125,4.40447998046875,-0.3730371594429016)` includes the original
common parent scale/translation. Its range remains 14.375. Both arms use that
same correction, isolating the directional contribution at local tick 87270.

Reference: Farbrausch Candytron, `genthree/data/candytron_final_064.csl` at
`8c8f82c2ae01133370e649bbc05916e7aceecadd`, especially the
[start004 scene](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2837-L2890).
Mode 2 uses the transformed +K as emitted direction; its translation does not
define that vector. The room material disables specular. Colors preserve the
original channel/256 conversion and light-channel exchange. Existing glyph
substitution and the room's actor/effects limitations remain explicit.

Farbrausch project data are attributed under
[CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).
The existing procedural topology adaptation retains its BSD notice in
`tools/nw06_raster_mesh.py`. No original mesh file, bitmap, font, soundtrack
or reference capture is embedded here.

`legacy-shaders.json` records exact pre-increment Bunt/start004 source and
generated-role digests. It authenticates compatibility, not original-film
fidelity. Do not reseal it to hide a changed legacy shader.
