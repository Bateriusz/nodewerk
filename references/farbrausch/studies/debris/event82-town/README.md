# Debris Event 82 — a source-linked town section and optical turn

Silent standalone editable visual study of fr-041 Debris (visuals and
direction by theunitedstatesofamerica/fiver2 and Farbrausch).
[Author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
raw project, texture, program, music or movie is redistributed.

This is a new detached candidate for #412, not an edit to the current
master or a trailer of the whole gap. Live baseline H3892a5e4 only
adds the separately published one-tick road; compiler and donor inputs
are the same pinned bytes as clean d9b4daa81fe5713ffefe4759a5c9cb787973fc42.
The file is editable using existing Nodewerk ordinary Common. No
runtime operator, CZ4, retained, history, custom material or
whole-film source verifier changed. The only scene represented is a
real opaque subset; the sky, remaining town groups, texture/lighting
parity and any historical image/post effects are not copied as proxies.

## Real duration, camera and geometry

Both pinned v14 author files independently select the one active
row 82, cam.noise.01n, for [536,560) beats within the open
[160,784) area. Only debris_9241.k opts into Buzz at 196 BPM
(1687 original 44.1kHz samples/eighth beat); its absolute 48kHz
source window is [7873585,8226134), duration 352549 ticks (~7.345 s).
The second author's BuzzTiming=0 corroborates the exact selected
scene, paths and source parameters, not the sampled beat clock.
No playback-speed or host timer substitution.

Store 5460 → Viewport 5451 directly binds six-key Euler/zoom spline
5443 (SHA dce3cf9808d903bddc707634af30dac833591a035bc22c9c74d6641b11d6e3f1).
The closed author phase is full [0,1] with no Shaker; use ordinary
stock layered_zoom V3 with identity arguments for both modifier
slots. Range is .125/4096 under the same reflected-X/32 chart,
physical 2:1 crop, six genuine key poses and scale 1.25→3. All 352549
phase samples compare against original integer Buzz: maximum
absolute stock normalized phase error 2.998393028974533e−6 at tick
2132. This is not a claim of exact x87 or original per-pixel rendering.

- Selected original house: 5442 → 5410 → 5388 → 5361 → 19724 →
  19717 → 19707 → 19691 → 19678. Four true brick wall pieces
  (19623–19626), dominant roof 19632, and three roof detail
  pieces 19627–19629. These are literal source cuboids, not
  boxes estimating missing shapes. Cube flag4 is bottom-Y;
  direct source UV-only operators 19665/19667/19666 use channel
  5→5, not geometry offsets. Center 19707 raw integer mask is
  (0,5), i.e. **X/Z centering**, no Y centering. The complete
  author input has eight geometrically identical secondary copies
  verified for the bounds, though their materials are not
  emitted. Offset by midpoint (−50,−39) before the genuine
  origin scale 1.25 and parent (+154,0,−12). The historically
  reused copy in another camera is not an allowed transform
  fallback. Source material owners 12050/31512/31580 use explicitly
  scoped matte Common colors rather than original textures.
- Actual ground: 5740→5730→13497, with its own −.125 source Y
  and exact four coplanar 256×256 grids (not the Event 72
  moving road). Reuse original UV endpoints (99,0)→(3,96)
  as one-sided finite surfaces. Two actual point sources
  5379/5385 under −24 X; only 5379 has shadow flag2. Road
  stays noncasting; source ambient 5380 is used with the matte
  adaptation. No city/wire/foreground pixels inferred beyond
  these genuine selected layers.

## Bounded actual tests

Stock nodewerkc validate passes (20 graph nodes, one primary HLSL,
no diagnostics, semantic SHA-256
86fa8f2560ddbf8ae713f61faadaaee6ecdf730c98629d58dbce5794652e6b3a).
Ordinary FHD leaf/source admission and actual portable linked
emission produce CSMain/FilmPrepare/FilmRefit and 2064 B of
prepared scratch, with closed V3, finite-receiver and selected
point-caster roles. This checks software output, not DXIL, EXE, RTX,
physical playback or full profile integration.

At actual FHD CPU pixel centers:
- tick 0 (440,342), wall19625 at depth 7.1089735. Removing the
  actual Center mask makes it empty, not the same house.
- tick 58758 (20,286), original roof detail19627 at 6.5324294.
- tick 117516 (384,342), wall19624 at 7.3876356.
- last tick 352548 (888,762), road_0_1 at 3.2865776; fixing the
  zoom wrongly yields 1.3693926. A separate finite top rail
  verifies exact source road UV and underside/caster exclusion.
  Outer 2:1 matte still black.

Run in an exact clean Nodewerk source checkout:
```
python -B event82.py --repo /path/to/clean/nodewerk --inputs /path/to/both/author/k
python -B check.py --repo /path/to/clean/nodewerk --inputs /path/to/both/author/k --graph noise-82-town.nwgraph
python -B /path/to/clean/nodewerk/tools/nodewerkc.py validate noise-82-town.nwgraph
```

No new actual master footage is claimed. Not a substitute for
blocked earlier cropped shots/direct-light or later master/qualification
decisions. FHD only; no QHD/UHD repeat or hosted workflow.
