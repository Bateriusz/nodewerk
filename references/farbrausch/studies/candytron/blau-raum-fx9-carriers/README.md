# Candytron: two moving light-carrier banks in `blau_raum_fx9`

Open [carriers.nwgraph](carriers.nwgraph). This is an editable stand-alone source layer, not a master replacement. The green `daten` boxes move on two independent height curves under the original fixed view. The authored half-open window is **[179.4375, 184)** beats / **[3,914,912, 4,014,455)** at 48 kHz. Nothing retimes the original 20,045-source-samples-per-beat clock. The current master retains its existing environment-placeholder child for this interval; no migration is proposed by this study.

## What the graph contains

- Exact source owners 4 and 5, distinct `Spline_73` and `Spline_74`, their own original scales and orientations, then their common carrier parent and the original whole-scene translation. The stored Y offsets at the two curve endpoints differ: branch 4 goes from −147,969 to +632,832 Q16; branch 5 from −474,113 to +851,968 Q16, before their fixed bases and parents. The nonuniform Y scale of owner 5 remains. The ordinary `Viewport` keeps its own fixed Euler position, orientation and 4:3 presentation.
- Both use the same `daten` source prototype and its five static repeat steps (3×2×2×3×2). The Render11 stock hierarchy cannot take 144 placement rows. The graph instead shares one editable cage containing all 72 source boxes after the **static** repeat transforms: 720 original quads, with no synthetic replacement geometry or sample-baked motion. One stock sharp refinement tiles each planar face while retaining its normal-independent material. The CPU check maps all 5,760 emitted triangles back to their original face planes, checks bounds, directed area and winding, then compares component rays against both the original boxes and emitted triangles.
- The original `daten` GlowRect, smooth blend and depth write retain the pinned same-owner Rotate Josie material. The original zero generated normals made its camera-normal texture sample the center; an explicit constant UV `(0.5, 0.5)` preserves that coordinate on this cage, whose computed normals are not consumed by the unlit material. One actual nonanimated directional from the same source viewport satisfies the required stock light port, and the original unlit material masks it out.
- The branch applies the original order to **this layer only**: seed blended toward RGB `(0,0,44)` in the 128×64 pool; X then Y Blur8; four actual Crashzoom rectangle sets; subtract `(33,95,112)`; gain `584/255`; Smooth merge back over the direct carrier draw. The source merge parameter is not an RGB interpolation factor. Unlike the missing Global42 mixed-pool effect, this chain is single-pool and uses stock RPT7 v6.

## Evidence and limits

From the repository root, using the exact final 1.01 CSL (SHA‑256 `11ef6a83302afd02cd702725558eb5886932f96b79d0deee246ed5b6512b5aeb`):

```sh
D=references/farbrausch/studies/candytron/blau-raum-fx9-carriers
python tools/nodewerkc.py validate "$D/carriers.nwgraph"
python "$D/check.py" /path/to/candytron_final_064.csl
```

The second command uses NumPy for a small CPU-only geometry check. `--emit` regenerates the exact graph. Stock CLI accepts 14 nodes; FHD emits 26 roles and 59,958 bytes of HLSL. FHD/QHD/UHD structural plans admit the same roster. World bounds are 9.306316 and 22.899414 on the source chart; no resource or coordinate limits were changed. Four interior chart rays independently identify one actual carrier from the intended owner. For example, at half phase `(475.5,20.5)` selects owner 4 clone 29 at depths `0.432326`/`0.437106`; `(501.5,137.5)` selects owner 5 clone 37 at `0.424797`/`0.427915`. The other owner and frozen first poses miss those two rays. These are geometric measurements, not frame captures.

The study excludes the enclosing room, deforming heart/performer and its dynamic light from the original mixed viewport. The coarse topology and inputs are source-bound; consolidating boxes and stock face subdivision changes hardware submission granularity and may change depth/blend order on overlapping transparent faces. It is not old-driver rounding, exact original rendering, or complete `blau_raum_fx9`. No original audio, DXIL package, Windows, CI, vendor GPU, or timeline changes.

[Original carriers and viewport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1378-L1446), [two source curves](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3856-L3864), and [callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4340-L4349): Farbrausch Candytron, [CC BY 3.0 source data](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE). No originals are embedded.
