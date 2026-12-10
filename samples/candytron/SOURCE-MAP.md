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


## start004 projected-material clock: portable source witness

From the repository root, run `python -B samples/candytron/verify_start004_clock.py`
and `python -B samples/candytron/test_candytron_start004_controls.py`. The first
command reads the real connected master and the stock Bunt/start004 sources,
independently checks **379,082 displayed ticks**, and reports signed pre-wrap
values separately from wrapped coordinates. Add `--fr-project PATH` to verify
the original Git blob (not a line-ending-converted copy); it is not included
or fetched. With an extracted source kit, pass the matching Nodewerk checkout
as `--sdk-root PATH` to the verifier. These programs are not export inputs.

Source: the [two Spline 12 keys](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3547-L3550),
[first cut](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4201-L4208),
[two returns and reset](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4434-L4464).
The label-7 matrix belongs to the projected glyph in pass 1 (zero-based),
stage 0. For a selected child tick, first reconstruct the absolute master
tick: `begin + (child_tick - local_begin)`. The source clock takes one floor
after that addition. Independently rounding the two components yields a
spurious phase of −6 at the start of the second short return, instead of +1.

This is an exact rational clock and **ideal** two-key pre-wrap translation,
not a bit-for-bit model of GenSpline's floating-point interpolation and
signed conversion. The stock late-layer multiplier is black at every sampled
entry and last tick; a wrapped sampler also masks integer-period errors.
Neither a black frame nor the wrapped result certifies the raw clock.

The donor authority is the complete [qualified Bunt opening graph](https://github.com/Bateriusz/nodewerk/blob/f62341039c856b4b9dc079176ca41bdcd002de82/samples/candytron-opening/bunt.nwgraph), not selected fields or a second local copy.
The late-layer observations are pinned to the [complete pre-increment
start004 child](https://github.com/Bateriusz/nodewerk/blob/c29149e338f11e21e99acb80f4177b8fd39b2ed6/samples/candytron/start004.nwgraph).
The verifier authenticates SHA-256 over Git LF source bytes, then parses
those same bytes. It also accepts a uniform CRLF checkout by converting
CRLF to LF; mixed endings, bare CR, BOM and all other byte changes fail.
These pins describe this source witness only, not a restriction on future
authorized scene edits. Requalify the witness when changing its baseline.

Nothing here activates a track or changes an exported film. The existing
start004 child remains an environment witness, not a restored room or actor.
Actual shader Tick/parameter binding, independent pre-wrap readback and
discriminating nonblack pixels remain open; no native, RTX or fidelity result.
