# Selected source route and remaining differences

**Reference:** .kkrieger by .theprodukkt/farbrausch, [fr_public project data
at exact revision](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/kkrieger3383.k),
editable v13 blob `228792226269f92ba4387165b9ada59ef31daeab`. The [data
notice](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/LICENSE)
specifies [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)
for the carrier. Historical code explains scene/multipass semantics; neither
it nor the carrier is executed or shipped. This attribution is not a claim
about a separate retail build, external assets, capture, or source recording.
The Nodewerk work is a new procedural interpretation of a selected source
route, with newly authored geometry, surface fields, cameras and score.

## Source-root scene coverage

The authored cameras select connected environments from source store
`17170 / s.end.stairs01`. Upstream portal bounds are visibility datums, not
drawn walls or dimension authority for the new CSG openings. Bounds below are
represented in this store's source coordinates; the source graph is not a
claim about final placement in every higher-level reference instance.

| Architectural datum | Source geometry / placement | Current evidence and boundary |
|---|---|---|
| Entry: 17164, `sc.en01` ↔ `sc.es01`; center X .5 | Visibility X[−.5,1.5], Y[−1,16], Z[−8,8]; repeated stairs from 17080. | Entry view and stairs only, not a reconstruction of all `sc.en01`. |
| 17160, `sc.es01` ↔ `sc.es02`; center X −15 | Visibility X[−15.5,−14.5], Y[2,19], Z[−8,8]. | Existing passage and landing. Original source width, bend-weight/mesh seams, material atlas and each original step are not verified. |
| 17155 `sc.es02` ↔ `sc.es03`; center X −31 | `17150→17143→17136→17130→17121` positions reusable 17080 at (−32,10,0). Source roof `17078→17062→17057→17040→17033→17020→9368` proceeds through half-pipe/Bend2 and a scaled rotated mesh. | Rebasing, an open elliptical CSG roof and representative ray hits reproduce the useful shape technique, not the vertex/UV map, glazing, or original curvature profile. |
| 17151 `sc.es03` ↔ `sc.es04`, then 17145 ↔ `sc.es05` | Centers X −47 and −63. `17144→17132→17126→17118→17109` places 17080 at (−48,15,0), `17137→17125→17124→17116→17108→17104` at (−64,20,0). Warm point 17117 range 10. | Two entered/photographed modules in the camera route with authored chamber dimensions and stock visual fields. |
| 17138 `sc.es05` ↔ `sc.es06`; center X −79 | Visibility X[−79.5,−78.5], Y[21,38], Z[−8,8]. `17131→17122→17112→17106→17102→17096` places 17080 at (−80,25,0) before its eased bend. Live 17113 point is (−82,32,0), range 20. Unconnected lookalike 17100 is not used. | Local `(x+80,y−25,z)`; center ray clears and side ray hits source-aligned opening. Stock curved vault, independent timber treads, reveal perspective, and source-placed point with independent brightness/fill. |
| 17133 `sc.es06` ↔ `sc.es07`; center X −95.5 | `17170→17168→17167→17165→17162→17158→17147→17139→17133` is a real input chain. Transform 17139 contributes (−95.5,30,0) to local portal X[−.5,.5], Y[−2,15], Z[−8,8]. Portal forwards its **input** 17127, not its linked es06 sector: the source [scene implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genscene.cpp#L1370-L1455) registers the incoming transform and keeps linked sectors as visibility references. | Store-frame bounds X[−96,−95], Y[28,45], Z[−8,8], not a second transform for es06. The independently modeled solid threshold is at local X −15.5. |
| Terminal chamber, `sc.es07` / 17127 | `17127→17123→17114→17107→17103` unites 17097, 17098 and 17099. For 17097, 17087→17089 constructs one slab, 17090 shifts Z+8, 17093 makes its half-turn pair, 17097 shifts X−7.5. For 17098, the `o.r1.end.leddar00` branch shifts X−.5 and uses its half-turn repeat with translation −15. For 17099, the reused `o.r1.wood.roof00` / 17057 shifts X−7.5. The scene and 17115 light inherit 17139. 17115's local (−12,7,1), range 16, becomes (−107.5,37,1) in the store, or (−27.5,12,1) in the authored child. | Center and jamb openings, two separated brick sides, paired stepped fixtures and a roof arch are independently drawable, ray-traced solids. Material, slab height/thickness, opening sizes and bright end wall are authored. The visible closure is a staging choice, not source topology evidence that other routes are closed. |
| `wood.01` side branch, 14790 | Separate visible relationship between `sc.en03`, `sc.es07` and `sc.en03i`; 14790 carries other local extents and its own higher-level placement obligations. | Inventory only. No validated transform chain connecting this separate context into the chosen authored master; no visible branch substitute. The rest of the map, secondary rooms, original engine visibility/game logic and interactive actions are explicitly omitted. |

## Material, light and composition residuals

Source class 0xd0 is the legacy one-material multipass implementation
([material code](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmaterial.cpp#L158-L367)),
not the different NW-42 Material 2.0 stack. The live graph downstream of the
selected `sc.es06` and `sc.es07` parents resolves these six exact stores.
Numbered positions below are legacy graph bitmap slots, not Nodewerk inputs.

| Source material | Live source inputs | Stock representation in this candidate / residual |
|---|---|---|
| 17836 `mat.bricks.big02` (0x20f) | Color 0: 25047 `t.wall.04d`; layered 2: 25085 `flat.bricks.big.bright01`, 3: 17926 `flat.drippings.01c4wood02`; independent lighting bump 4: 25089 `b.bricks.big01`. | `brick` uses independent analytic RGB and signed tangent bump at fixed geometric depth. It does not reconstruct the selected mesh's UVs, per-layer transforms, brick tint/drip multiplication or bitmap bump function. |
| 13595 `mat.wood.00` (0x20f) | Color 0: 25737 `t.wood.drrty01`; bump 4: 13793 `flat.wood.drrty01bmp`. | `vault_wood` is a stock projected field on new stock elliptical solids. No original wood grain, dirt maps, shrinkwrap, mesh directions or filtering/mip equivalence. |
| 25718 `mat.wood.drrty01b0` (0x20f) | Color 0: 25788 `t.wood.drrty01b0`; bump 4: 25775 `b.wood.drrty01b`. | `timber` is independently adjustable RGB/bump on treads/paired fixtures. Exact finish, scale and texel tangent direction are not established. |
| 15844 `mat.wood.00b` (0x20f) | Color 0: 25737; layer 1: 15088 `flat.rect.01`; primary bump 4: 13793. Link 5: 15062 `b.rect.01` resolves, but is not sampled in the observed 0xd0 + 0x20f light/texture paths. | Treat the two distinct live color appearances as authored timber and trim, not a reproduced composite. Do not propose second-bump support based on an unconsumed link. |
| 22353 / 22355 `mat.glow.opaque.01c/.01d` (0x8117) | Environment slot 6: 22351/22352 `t.glow.opaque.01c/.01d`; separate late depth-equal pass under stored flags, not a baked point light. | Emissive porcelain and authored, separately positioned point lights/louvres. No reproduction of the environment-projection texture, late depth-equal combiner or whether a matched view looks identical. |

The source's base/light/shadow/multiplicative-color pass sequence is not
recreated by claiming multiple passes for a stock Common solid. The engine
already shades direct points, occlusion and independent RGB/normal fields on
the actual opaque architecture. 0x20f does **not** set the legacy 0x0400
alpha gate; these wall/wood findings do not establish a need for alpha
coverage, arbitrary texture sampling, additional bump layers, a new runtime
or DXR. Exact layering, environment/glow appearance, historic sampling and
compositing should be compared in representative source/native stills first;
record a concrete requirement and a reduced control before enlarging the
operator contract.

Further evidence to converge on production: capture aligned entrance,
high/low stair, transition and terminal stills + one moving traverse with
legal reference handling; check proportional discrepancies, brace/roof
shapes, tile scale/dirt, introduced closure tone, contrast and camera
readability rather than treating graph reachability as fidelity. Qualify one
native FHD Common EXE and validate real playback/video and sound. No score
impersonation, added CI lane, or claimed visual/RTX result.
