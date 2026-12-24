# Debris • Sound 07: the second Southcentral building

Open `sound-07-tail.nwgraph` in Nodewerk Studio. This is a separate
opaque-world study intended for the second half of Event 57, not a cut
in the master or a replacement for the complete original shot.

Adapted from **fr-041: Debris** by Farbrausch, visuals and direction by
theunitedstatesofamerica (fiver2), from the [pinned author projects][upstream]
under [CC BY 3.0 Unported][license], with [original release credits][credits].
No original project, shader, bitmap, font, video, executable or soundtrack
is copied into this graph.

[upstream]: https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris
[credits]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt
[license]: https://creativecommons.org/licenses/by/3.0/

## One event, not two cameras

Both pinned v14 author files (Git blobs `c325456c7fd64acc471aae210107ad9aaa168f01`
and `8d1b57b9aa7469464fd70a02102df126871fd39a`) give the same closure from
bare `root` 666. In [112,128), the reachable timeline rows are
57/1156 `cam.sound.07` from [96,128) and 128/10474 early post from
[32,160). Timeline rows for 79, 148 and the apparently overlapping
11488 (row 45) do not belong to that root closure. The inspected
author documents have no numbered alternate `root_N` entry. The
canonical source camera does not cut or reset at beat 112.

Reuse the [approved Sound 07 scene](../sound-07/README.md)'s 470065-tick
camera unchanged, including 1109 (blob hash
`a3c4903a0e4170d6a478de009bad170dac5895cf1b93a1b01ec335cd2d3acb6d`),
Shaker 1137, 2:1 aperture, both point lights, all four road surfaces and
the first six Southcentral parts. The exact source tail is
**[1645227,1880260)** at 48 kHz, cue-local **[235032,470065)**, not local
zero. Across that half, normalized phase goes from nearly .5 to nearly 1
at the last active tick, so zoom rises from 1.0625 to 1.125 and Shaker
uses its continuing original phase. All earlier production controls
and original camera keys are unchanged.

## Another original opaque shell

Continue the same 1421 → 320 → 19063 → 19234 group, but select
**19213** (−7 X) → 19181 → store 19961 → 19957 → 19951 → 19966 →
19964 → 19960. Its source origin is **(5,.125,72)**, not the first house's
(7,.125,75). Branch 19958 binds roof owner 31512 to primitive **19945**;
branch 19953 binds opaque brick owner 12050 to **19935, 19937, 19936,
19934**. All are original one-cell cuboids with bottom-origin flag 4.
Both branches' UV0 transforms do not move vertices. The admitted parts
cast light-948 shadows and use flat Common material approximations.
This does not reconstruct the secondary sheets, windows, mouldings,
other city geometry or all source pixels.

With the approved predecessor as the no-neighbor control, at the tail
opening tick 235032 FHD (1243,80) sees **19936** at .9857 units instead of
a clear sample, and (1894,808) sees **19937** at .6781 instead of road at
1.7994. At tick 352548 the latter pixel hits **19936** at .6730 rather than
road at 1.8369. At 470064 it remains on 19936, while (1054,80) gains its
upper silhouette at 1.1874. Placing these parts at the older house's
(7,.125,75) gives different owners and depths, not the same composition.
Clear samples are not a match to historical sky or post. The roof
and all four walls are authored; first-hit ownership is demonstrated only
for the two named walls.

## Original layers still missing

The three actual world credit draw routes still use material **1279**,
the original shared atlas `t.credits.01`, display RGB
`D + S - D*S` screen blend and depth test without write. Their original
drivers 1053/1052/1054 translate **local X** by `+2u / +3u / -2.5u`.
Their outer quarter-turns and scales turn that into source-world
`+2.75u Y / -3u Z / +2.5u Z`; neither all-still cards nor screen-space
alpha-over preserve that. Stock zoom presently rejects fixed-FOV ordered
layers, so none of these draws is quietly substituted.

The moving original sound cube follows 1070 → 1387 → 1383 → 1376 →
1362 → 1344 → 1330 → 1318 → **Explode 1307**. The separate positive
X motion, rotation and source-time drive feed a seeded per-face
mesh explosion; neither an intact box nor earlier Debris fracture data
would be its reconstruction. Early source post **10474/10464** still
runs on the separate [32,160) clock (phase near .625 through .75 across
this tail). It is not the newer montage's late Glare. These, remaining
geometry passes, and original material fidelity stay open. No engine
or held effect was modified.

Run `python references/farbrausch/studies/debris/sound-07-tail/check.py`.
It verifies stock CLI admission, the late owner/depth controls, continuous
camera phase across the tick-235032 split, FHD/QHD/UHD structural lowering
of a temporary two-cue witness and editing/saving/reopening/undo in Studio.
It does not compile DXIL, run a device, play the original or alter the
master. The already linked first half remains unmodified. At beat 128 a
separate canonical direction study is possible; it is not part of this
candidate.
