# Debris • Event 52 source camera and street

Open `visuals-02.nwgraph` in Studio for the street layer of the original
`cam.visuals.02` shot. This is a new editable scene fragment, not a reconstruction
of the cards, city, animated cube or complete frame.

## Source and 48 kHz clock

Adapted from [Farbrausch, fr-041 Debris](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris)
([release credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)).
The two v14 author documents, `debris_9241.k` Git blob
`c325456c7fd64acc471aae210107ad9aaa168f01` and `debris_9241_c.k`
`8d1b57b9aa7469464fd70a02102df126871fd39a`, agree on active timeline row 52,
the visible street and point-light routes below, and the 136-byte camera
spline blob.

- Row 52, lane 1, owns beats **[64,96)** with normalized source interval [0,1].
  It is distinct from Event 55, which ends at 64. At 96, Event 57 takes over.
  Integer Buzz transport (1687 samples per eighth beat at 44.1 kHz) maps
  those three boundaries 64/80/96 to 940130/1175162/1410195 presentation
  ticks. This child runs local ticks **[0,470065)**; the script boundary
  at beat 80 is not a camera reset.
- Store 1153 uses Viewport 1141, with scene 1122 and direct spline 1123.
  The two active source keys are position
  `(-91.07527924, 48.62534332, 63.13606644)` to
  `(-90.42170715, 48.38030624, 62.74517059)`, authored Euler turns
  `(.04954499,.33578655,0)` to `(.04954499,.33778656,0)`, and zoom
  1 to 1.125. The source [Viewport callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1067-L1091)
  samples that input and applies zoom to both focal axes. The Common
  representation uses the existing 2:1 viewport and source near/far
  .125/4096 in the shared chart divided by 32. Both mandatory optical
  modifier slots are identities: this route has no intervening Shaker.
  No historical x87 or raster parity is inferred.
- Scene 1122 reaches Load 1086 → Store 1414 → SceneAdd 1413 → Transform
  1412 → Load 1406 → street Store 13497. Reuse the four original 256-unit
  street surfaces of that store, but apply this scene's additional **−0.25
  source Y** (−1/128 local) before the chart. Retain the source UV0 mapping
  and all four caster exclusions. Light branch 1085 → 1039 selects ambient
  997 (RGB `0x283840`) and point 998 (`0xffffe0a0`, intensity 1.875, range
  192) with parent X translation −24. The graph uses the same chart
  `(-(x+174),y−3,z−42)/32` consistently for road, lamp and eye. Its gray
  material approximates the original concrete; the original marks,
  secondary maps, distance fog, cloud and shadow rendering are not reproduced.

## Evidence and bounds

Run `python references/farbrausch/studies/debris/visuals-02/check.py` from the
repository root. It runs the actual stock `nodewerkc validate`, independently
tracks foreground owners via the stock CPU renderer, verifies Studio
edit/Save/reopen/Undo, and lowers an ordinary three-cue **disposable
composition** in all FHD/QHD/UHD profiles. The phase-correct Event 55 input
is reused from the existing typed prefix witness, followed by Event 52
at master tick 940130 and local zero. Each profile lowers ten shader roles
with a distinct linked scene owner for Event 52 and actual ordered
preparation, refit, rendering and shared composition commands. This is
source and command lowering, not compiled DXIL, rendered frames, player
playback or a shipping-master change.

At FHD (960,900), the finite street owner is selected at local ticks
0/235032/470064, with depths 2.30103/2.37036/2.43522 (local units). Skipping
the authored parent translation gives distinctly nearer depths; the
same shot's last interior row (1019) hits, and row 1020 is black outside
the original aperture. Vertical half-angle tangent changes from .5 to
.4444445. These are CPU/source witnesses, not original-frame image matching.

Do not insert a proxy for the missing moving cube: Event 52 loads store
1382, whose own rotation/translation path reaches **Explode 1295**
(operator `0x134`), not the simpler Event 55 box. Credits cards, enabled
concurrent script 80 and 109/108, post 10474 and other visible branches
remain open. This addition does not touch the existing Event 55 integration
writer, the shipping master/score/catalog, cloud, Sunset, workflows or
engine. Count no new shipping coverage until the actual master is adopted.
