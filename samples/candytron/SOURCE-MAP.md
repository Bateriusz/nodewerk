# Candytron source and product mapping

Reference: Farbrausch **fr-030: Candytron**, `genthree/data/candytron_final_064.csl`
at `8c8f82c2ae01133370e649bbc05916e7aceecadd`.

| Product input | Source/consumer relationship | Delivery boundary |
| --- | --- | --- |
| `bunt.nwgraph`, first clip `[0,174542)` | Same fifteen-node editable source as `samples/candytron-opening/bunt.nwgraph`; two ordered quad subdivisions, nested SRT, source camera, point light, ordered materials and late color | Actual source-derived raster implementation; native and visual comparison remain required |
| Six GlowRects and mip chain | Original procedural material sequence, camera-normal UV inputs | Procedurally generated GPU images; no stored source bitmap |
| `030` glyph material | Original camera-position projection and ordered second material pass | Fresh polygon contours substitute for Arial; full font fidelity remains open |
| 1,930 late-color steps | [Layer after the viewport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1504-L1520), [Spline 13](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3551-L3557), [cubic consumer](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmisc.cpp#L454-L511) | Converted finite editable keys; not five live cubic controls |
| Later nineteen clips and thirteen other children | Existing authored environment, camera and color studies | Their contents and timing are unchanged by Bunt integration; remaining geometry, actors, textures and effects are still incomplete |
| `neutral-clock.song.json` | Independently authored marker score, endpoint 4,712,621 | Transport aid, not the original soundtrack |

The complete original demo is not implemented. Existing timing coverage is not
visual fidelity. The old physical transport observation and owner visual
rejection remain historical; they do not qualify this new first child.

The [opening source documentation](../candytron-opening/README.md) records the
light color conversion, material ordering, procedural glyph substitution and
4:3 framing. The [wire contract](../../docs/nwp-format-v1.md) and
[direct/linked proof](../../docs/ci/bunt-film-native.md) describe their executable
consumers. Those implementation and diagnostic sources are not additional
product scenes or a change to the original master chronology.

Project data attribution: Farbrausch and contributors, [CC BY 3.0](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE).
The procedural mesh adaptation retains its separate BSD notice in
`tools/nw06_raster_mesh.py`.
