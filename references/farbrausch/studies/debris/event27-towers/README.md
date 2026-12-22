# Debris Event 27 — tilted camera on two source towers

Silent, editable standalone visual study of fr-041 Debris (visuals and
direction by theunitedstatesofamerica/fiver2 and Farbrausch).
[Author projects](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). No original
raw project, texture, program, audio, or rendered movie redistributed.

This is a candidate additive study for #412, not linked to the master.
Live baseline 60883e31 adds only the separately published Event72
and Event82 study files relative to the stock compiler/stable bridge
header at d9b4daa81fe5713ffefe4759a5c9cb787973fc42. No new runtime or
post-processing operator, shared file, role verifier, or timeline change.

## Authentic window, camera, and optical controls

The two pinned v14 author files select row 27, cam.tower.towers.01,
under row 132 e.ipp.01nn on the same [680,704) beat interval.
This is the opaque scene branch, not row 132's output. Only
debris_9241.k uses BuzzTiming=1 at 196 BPM (1687 original 44.1 kHz
samples per eighth beat). Its 48 kHz interval is [9988877,10341425),
352548 ticks (~7.345 s), with complete source phase [0,1).
The companion project corroborates literal selected rows and paths;
its BuzzTiming=0 does not establish the canonical beat clock.

Actual store 7214 → Viewport 7212 → Shaker 7204 → Euler spline 7196.
The five active spline keys have exact source phases [0,.25,.625,.75,1],
literal local eye and Euler tuples, Zoom 1→1.5; the editing sentinel
after key five is not an extra active key. Shaker 35 has both X/Y
.00799999945 amplitudes and both 11.875 frequencies, not a held pose.
Stock Common layered_zoom V3 can represent this uncropped camera;
its required second (mode 1) slot is identity, not a fabricated
second Shaker. Original viewport uses near/far .125/4096, horizontal
zoom 1 prior to spline, original source-size 2:1 crop, and closed
reflected-X /32 chart. Applied on the full 352548-tick interval.
Max difference between stock normalized and original integer Buzz
phase is 3.039836883544922e-6 (tick 347320). This is not a claim of
archival x87 opcode or per-pixel parity.

## Distinct opaque layers

- Left-side Clothing01 actual occurrence 7172→7163→15950→15949:
  seven exact source cuboid recipes (one original side-wall
  repeat adds an eighth element): two roof slabs 15873/15874,
  16173 side walls, and 16216/16225/16229/16231 exterior/upper
  walls. Parent quarter-turn Y -0.25 and translation (-75,6,6)
  applied at the original parent, not taken from another clip.
  X Center 16339 uses raw (0,1) on the paired 43.5-unit repeat
  and ends with centers ±21.75 in its local X chart.
- Right-side Clothing02 exact 7173→7168→7162→16157→16156:
  roof 16089, four 15963/15964 upper enclosure walls and two
  15957 side walls. Original outer scale 1.25, separate offset
  (-12,28.125,+40). Center 16138 uses raw (0,5); actual two
  paired wall groups are centered at X=Z=0, their coincident
  secondary surface bounds checked. Side wall 16106 uses (0,1)
  and exact 47.75-unit repeat. UV-only transforms 5→5 do not
  translate geometry. Bit4 of the source cubes origin is bottom-Y.
- Authentic point caster 7188 after −24 X and ambient 7189 use
  matte Common shading, not source textures or shader behavior.
  Retained source cuboids are exact geometry selections, not
  substitutes for windows/doors, rooftop fittings, Cloth03/05,
  authored particle motion, sky 7198, source fog, or Post 10474.
  No held positions are rendered for unsupported animated layers.

Original engine operators and conventions used to interpret the author
data: [mesh.Center/Multiply/Transform](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp),
[Scene_Transform/Scene_Light](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genscene.cpp),
[Euler basis](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_types.cpp#L2692-L2735),
[Viewport spline integration](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L965-L1092).

## Boundary checks

Stock nodewerkc validate passes (24 nodes, one primary HLSL, no
diagnostics, semantic digest
sha256:v1:d207403c2ef9a1ccc4116e2cdf68cb26bbf46879c4940f9fe4410f64723c6cce).
Stock FHD leaf admission and portable linked lowering emit CSMain,
FilmPrepare, and FilmRefit, 2528 B prepare scratch, 13 frame ops.
Five actual FHD CPU pixels discriminate the two towers: at tick 0
(8,628) source wall 16216 depth 1.3610, and (1032,756) roof 16089
depth 3.4701. Removing the real parent rotation changes the first
owner to 16229 (1.9566). At tick 176274 (1480,692) side 15964 depth
3.0999 is **not** the unshaken 3.0285; the forward basis distance
is 0.0112761. Sparse checks only; no real compiled DXIL, GPU, QHD/UHD
or historical render equivalence demonstrated.

Run from a clean Nodewerk checkout with both original .k inputs:
```
python -B event27.py --repo /path/to/nodewerk --inputs /path/to/both/k
python -B check.py --repo /path/to/nodewerk --inputs /path/to/both/k --graph towers-27.nwgraph
python -B /path/to/nodewerk/tools/nodewerkc.py validate towers-27.nwgraph
```
