# Theta's late floor and terminal frames

## An editable floor, not a reconstruction of its scene

The final project's `floortorus` is event 103, beats **[448,512)**. Its
[editable `nw.mesh.assembly@6` recipe](floor-torus.assembly.json) contains
no baked vertices, textures or frames. Source operator IDs are the zero-based
indices in [`theta_final.k`][project] (`abe5e5e1…d30c2f48`):

| Owner | Source | Editable behavior |
|---|---|---|
| Torus 1779 | byte 209040, `Mesh_Torus(60,4,.5,.125,.5,1,2)` | Closed 60 × 4 torus. Flag 2 lifts the mesh by its minor radius; flag 1 (absolute radii) is off. See the [original torus algorithm][torus]. |
| Transform 1783 | byte 209572 | Scale X/Z by 187.25, Y by .001; translate Y by −11.617. Two exact binary factors (8 × 23.40625) fit the ordinary per-step scale range. Coordinates remain in source units. |
| MatLink 1790 | byte 210540 | All faces, source material 1820 `mat.BWSquareWaveFB2`, pass 0. This preserves ownership; it does not implement the shader. |
| TransformEx 1799 | byte 212760 | Transform **UV0→UV0**, not positions: scale (3.755,16,1), turn Z by .25, translate (15,.1,−2). Face corners retain the two wrap seams. |
| Scene 1800 / gate 1806 | bytes 212864 / 213324 | Rotate the physical geometry around Y by .008 turns; `floortorus` is not submitted outside its event interval. |

Material 1820 reads Store 404 `tex.BWSquareWave`: flat black 374 followed
by white rectangles 379, 387, 391 and 398. The existing editable
[`square_wave` image in Wormhole][wormhole] has the same 512 × 512 dimensions
and brush parameters in this order; reuse it rather than shipping an image.
The material also has time-dependent UV and color writes (parameter 40 and
packed parameter 28) and additive/depth-read flags `0x2200`. A stationary
square wave pasted onto the torus would not be its source appearance. Nor
does this leaf reconstruct the surrounding Gen12 scenes, the incoming
retained target, the lights, or the camera. It is intentionally not a master
cue or a standalone scene with invented inspection lighting.

From the repository root with the licensed submodule initialized:

```sh
python references/farbrausch/studies/theta/visual/late/floor_torus.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k
```

This reconstructs the owner parameters, checks them against the editable
asset, and uses the stock assembly reader, interpreter, portable RPG1
encoder/decoder, and channels15 reader. Independent equations check all 240
positions (within .0003 source units in X/Z and .0000005 in Y), the 240
closed quads' winding/indices, and all 960 transformed UV corners. Use
`--write new-file.json` to generate a separate editable assembly from the
original. These are geometry and image-input checks, **not** a rendered
frame, an archived demo run or a hardware result.

## What the pinned demo player does after beat 592

For [this checked-in player configuration][configuration] only, **[592,609)**
has black screen RGB. This conclusion comes from the original project's
control flow, not a guessed hold of the last frame:

1. Of 105 saved events none is zero-length. The last three to expire, 2
   (`fade-out`), 19 (`endscroller`) and 47 (`generation12ende`), all end at
   beat 592. [`AddStaticEvent`][static] uses a half-open interval. Without
   a `FirstEvent`, [`Exec_Misc_Event`][gate] does not execute its child.
   No reachable `Misc_Trigger` (0x07) arms a dynamic event. This build has
   `sLINK_KKRIEGER=0`; it does not call `Game->AddEvents`.
2. Follow `root` 534 → 533 → 532, stopping at event gates. Select 512's
   scene branches stop at 591, 624, 698, 727, 828, 858, 926, 981, 1112,
   1175, 1176, 1474, 1530, 1623, 1729, 1829 and 1830. The closing scene
   (1798 → 1789), five intro branches (545 → 540–544) and five fades
   (524–526,529,530) are gated too. There is no live camera, scene-sector
   or portal paint path. The only remaining leaf is material 494, drawn by
   the two rectangular Layer2D bands 527/528. The bands are *not* full-screen
   black-fill geometry.
3. [`mainplayer.cpp`][player] clears the screen before executing the root
   each frame and paints the black letterbox after it. The [demo-player
   pool][pool] has zero offscreen overlay slots (the tool has four sizes).
   A [merge with missing inputs][merge] returns; a [size-4 layer with no
   input][layer] allocates the [screen target][alloc], uses the master
   viewport, and cannot copy a prior bitmap from the screen. The bands
   have flags 0 and untextured `mat.BlackSub` (494; `BaseFlags=0x6000`).
   Its [reverse subtraction][blend] cannot brighten an already-black
   display. Both covered and uncovered RGB therefore remain black.

On the 48 kHz authored clock this is `[12354783,12709566)` samples. The
[original loop][songend] checks the song length (609 beats); this is not a
statement about presentation cadence or an archived executable's settings.
The editor's render-target pool and other build variants are expressly not
covered. **No time was added** to the 352-beat linked master; this disjoint
source finding does not fill [352,592) or establish complete-film fidelity.

This adaptation has the same [attribution and CC BY-SA 3.0 license][license]
as the other Theta study sources.

[project]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k
[torus]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3729-L3842
[wormhole]: ../../../../../../samples/theta/wormhole.nwgraph
[configuration]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/player_demo/demo_config.hpp#L13-L48
[static]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L1065-L1082
[gate]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L2632-L2648
[player]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/mainplayer.cpp#L514-L563
[pool]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.hpp#L18-L24
[merge]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1394-L1429
[layer]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1544-L1585
[alloc]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L576-L605
[blend]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/materials/material11.cpp#L447-L466
[songend]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/mainplayer.cpp#L423-L450
[license]: ../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content
