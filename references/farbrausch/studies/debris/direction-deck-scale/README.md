# Debris • Direction: original scale of the two lower decks

Open `direction-deck-scale.nwgraph` in Nodewerk Studio. This is a separate
source correction to the [earlier direction study](../direction-bridges/README.md),
not a master edit or a completed Event 86 reconstruction.

Adapted from **fr-041: Debris** by Farbrausch, visuals and direction by
theunitedstatesofamerica (fiver2), from the [pinned author projects][upstream]
under [CC BY 3.0 Unported][license], with [original release credits][credits].
No original project, shader, bitmap, font, video, executable or soundtrack
is copied into this graph.

[upstream]: https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris
[credits]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt
[license]: https://creativecommons.org/licenses/by/3.0/
[registry]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkops.cpp#L3732-L3745
[transform]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3524-L3540

## Independent camera, scene and post

The two pinned v14 author files (Git blobs
`c325456c7fd64acc471aae210107ad9aaa168f01` and
`8d1b57b9aa7469464fd70a02102df126871fd39a`) agree. Bare root 666 reaches
Event **86/1159**, `cam.direction.01`, over **[128,160)**. It selects viewport
1148, scene 1130, Shaker 1135 and camera blob 1107
(SHA-256 `7eb804277217212bd3759ffa13d520535f67f18b894af3c0d1186f80b6b984fd`).
The eye/roll/zoom path, 2:1 aperture, city vibration and all lighting
controls are unchanged from the direction study. Ambient is 1056; point
1037 casts and point 1064 does not. The separate train clock is unchanged.
The source window is **[1880260,2350324)** at 48 kHz, with local
**[0,470064)**. The shot has no Sound 07 optics or scene proxy.

The only other active row reached from the same root during this window
is early Post **128/10474 → 10464**, on its own [32,160) clock. Scripts
79/148 and the overlapping Rorschach camera 11489 are not part of this
root closure in either author document. The study does not reset or
recreate early post, fuse it into the camera, or substitute the montage's
late Glare.

## Correct the positions, not just the thickness

The direction branch **1130 → 1100 → 1058 → 992** selects two separately
placed `o.bridge.b2b.02` (32711) decks:

| Scene placement | Ordered source geometry path |
| --- | --- |
| 967 at (4,2.125,1), +.25 Y turn | **944** → Multiply 930 (2 × 57.75 along local X) → 905 → 32711 |
| 965 at (−55,−12,−47), no rotation | **942** → Multiply 928 (4 × 57.75 along local X) → 903 → 32711 |

Both intervening 0x88 operators have mask 0 and uniform **1.5×** scale:
[the registry][registry] binds them to position-space
[`Mesh_Transform`][transform], not the UV-only `TransEx` mappings.
The [earlier direction graph](../direction-bridges/direction-bridges.nwgraph)
used the correct centered primitives and repeat counts, but omitted
both scales between Multiply and the scene placement. Accordingly both
the plate dimensions and their earlier repeat/strip centers must scale
about the corresponding source origin, before outer rotation and the
shared moving parent. This corrects **24 + 48** editable plate instances,
without replacing the shapes or changing any other scene record. The
repeat spacing is **86.625**, crosswise strip centers
**−8.4375/0/+8.4375**, and the local deck center height **26.0625**
after the omitted factor. The corresponding source-world heights before
city vibration are **28.1875** and **14.0625**. The preserved two
primitive definitions are shared, not conflated with train or roof geometry.

The much higher 966 occurrence has a separate **4×** scale and simultaneous
Y/Z turns through 943 → 929. It was not moved into these foreground roles
or added without an independent visible source witness. The other bridge
surfaces, opaque details, world cards (screen blend/read-only depth),
historical textures, sky and early post stay outside this increment.

## Reciprocal controls

At FHD local tick 0, near plate 967 replaces clear at (480,250), and
at (1517,255) is in front of Park05 (depth .7768 versus 1.3970). The
corrected lower plate 965 replaces road at (450,780) (1.2047 versus 2.4021).
Conversely, road is correctly visible at (345,386) where the old unscaled
plate incorrectly occluded it. Scaling the box sizes alone, leaving the
old centers, reproduces those older owners rather than these controls.
At the midpoint the corrected lower plate is in front of Rosen at
(124,900); the train at (293,412) and cube at (1453,153) retain their
own owners, depths and RGB. At the final active tick a near plate now
covers a different cube ray at (1308,264). These are sparse stock CPU
results, not direct historical raster or GPU results.

Run `python references/farbrausch/studies/debris/direction-deck-scale/check.py`.
It verifies stock CLI admission, all 72 source positions and rotations
at sampled ticks, the reciprocal controls, a temporary ordinary
FHD/QHD/UHD structural link, and Studio edit/Save/reopen/Undo. No DXIL,
player, physical device, production registration or master splice is
performed here.
