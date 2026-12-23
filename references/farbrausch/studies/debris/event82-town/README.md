# Debris Event 82 — a source-linked town section and optical turn

Silent standalone editable visual study of fr-041 Debris (visuals and
direction by theunitedstatesofamerica/fiver2 and Farbrausch).
[Author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
raw project, texture, program, music or movie is redistributed.

This standalone study extends the Event 82 graph at PR #412 head
`c2557167`; it does not change the master montage. The file is editable using existing Nodewerk ordinary Common. No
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
- Four additional placements of the same original house shell are visible
  to the source scene via `5423 → 5748 → 5747`. In placement / uniform
  mesh scale / mesh load order these are **5741/5731/5721** (−¼ turn,
  −154,0,168; ×1.375), **5744/5734/5723** (+¼, 88,0,−28; ×1.375),
  **5745/5735/5724** (+¼, 36,0,136; ×1.25) and **5746/5736/5725**
  (+¼, 16,0,170; ×1.25). Each load resolves to store 19724 in both
  original projects. Apply X/Z center to the mesh, scale about its local
  origin, then rotate and translate. Reflect X in the Nodewerk chart;
  quarter-turn yaw changes sign. The 32 added placements share the eight
  editable primitive hulls and their matte material adaptation, but have
  independent instance IDs and transforms. Other groups, including the
  other house meshes under 5742 and 5743, are not represented.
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
417523bb5398f99108e663efd49408abb9c0611d5806b77e33ae5403705e7300).
Ordinary FHD leaf/source admission and actual portable linked
emission produce CSMain/FilmPrepare/FilmRefit and 7312 B of
prepared scratch, with closed V3, finite-receiver and selected
point-caster roles. The FHD leaf also passed ordinary `compile-package` with Linux DXC
1.8 dev 4662-416fab6b (developer override), followed by `inspect --allow-dev`
with default integrity checks, 66,835 bytes. This is not a shipping package,
executable, physical playback or full profile integration.

At actual FHD CPU pixel centers:
- tick 0 (440,342), wall19625 at depth 7.1089735. Removing the
  actual Center mask makes it empty, not the same house.
- tick 58758 (20,286), original roof detail19627 at 6.5324294.
- tick 117516 (384,342), wall19624 at 7.3876356.
- last tick 352548 (888,762), road_0_1 at 3.2865776; fixing the
  zoom wrongly yields 1.3693926. A separate finite top rail
  verifies exact source road UV and underside/caster exclusion.
  Outer 2:1 matte still black.

The added walls replace three previous misses: at tick 0 (762,378)
belongs to 5744, and at tick 176274 (929,408) and (463,412)
belong to 5745 and 5746. All three expose wall 19623. Removing the
instances changes both color and depth. Substituting ×1.25 for 5744's
source ×1.375 moves depth at the first pixel from 5.490899 to 5.572938.
For 5741 a separate downward world-space ray hits asymmetric roof detail
19627 instead of road; this is **not** evidence of camera visibility.

Run in an exact clean Nodewerk source checkout:
```
python -B event82.py --repo /path/to/clean/nodewerk --inputs /path/to/both/author/k
python -B check.py --repo /path/to/clean/nodewerk --inputs /path/to/both/author/k --graph noise-82-town.nwgraph
python -B /path/to/clean/nodewerk/tools/nodewerkc.py validate noise-82-town.nwgraph
```

No new actual master footage is claimed. Not a substitute for
blocked earlier cropped shots/direct-light or later master/qualification
decisions. FHD only; no QHD/UHD package, hardware or hosted workflow.
