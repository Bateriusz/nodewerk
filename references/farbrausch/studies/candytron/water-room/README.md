# Candytron Water room reference

This editable source study covers the room and the ordered RGB post of the
original Water interval. It is not the Candytron master or a complete Water
reconstruction. It does not ship a standalone package or artifact. The three
directional lights use their original **entry-world** directions throughout the
study; moving directions, the animated actor, and the deforming Water surface
are outside this graph. The shared `rotate_mat` material adaptation retains
Nodewerk's existing procedural stand-in outline for the “030” glyphs, not the
original font.

## Attribution and adaptation

This study adapts *fr-030: candytron* by Farbrausch. The pinned upstream
[Candytron project-data notice][data-notice] releases the project files,
meshes and music in that directory under [CC BY 3.0 Unported][cc-by-3].
The [original production credits][credits] name chaos (engine and tool
code), ryg (mesh engine, post-processing, packing and tool code), gizmo
(textures, models, animation and timing), and kb (music, sound code and
voice synthesis).

- **Room geometry and motion:** The source room mesh was translated into
  an editable control cage and uses Nodewerk subdivisions and materials.
  The fixed view, animated room parent and source clock were adapted from
  the original cut. The three lights retain their entry-world directions
  rather than following the original moving directions.
- **Materials and post:** The procedural “030” outline is a Nodewerk
  stand-in, not the original font. The ordered RGB effects and Label 9
  multiply layer were translated into Nodewerk's RGB8 filter and layer operations;
  this is not a pixel-identical rendering.
- **Not included:** The animated actor, deforming Water surface and
  original soundtrack are not part of this study. The CSL and PAC are
  sources for comparison; no original demo executable or PAC is bundled.
  The notice above covers the named upstream project data, not broader
  reuse rights for other assets or binaries.

## Source and clock

The [original script][csl] at fr_public
`8c8f82c2ae01133370e649bbc05916e7aceecadd` selects Water for beats `[216,232)`
(lines 4314–4327). Its independently decoded 74,281-byte
[PAC][pac], Git blob `4feddf177fa4410710427be3053125313842a437`, records cut bounds
at bytecode offsets 2062/2064 and the selected rendering chain at 19231–19361.
`walk_scene_room` comes from lines 1877–1893 and is actually loaded and added
at lines 2542–2545. `room_cage` is the editable 64-quad first-subdivision
control cage, with source half-edge ranks and separate UV boundaries;
the remaining two subdivisions are stock. The fixed look-at viewport and
moving Label 38 parent are distinct. The graph owns local ticks
`[0,349083)`; its existing camera source-clock window pins original origin
4,712,621 and exclusive end 5,061,704. Both room motion and the Label 9
multiply layer consume this phase, not time normalized by local duration.

## Ordered post

`water_render.rgb_filter` opts into recipe v5. It samples the 1024² room into
256², subtracts RGB 37 before the first gain/store, and performs the X and Y
blur (weights 64 and 128) then two signed XY blur passes (±9/8 and ±18/8
pixels, weight 67). Both pairs of each pass preserve the ordered logical RGB8
stores. The filtered branch is tinted by subtracting `[36,105,96]` and using
gain 468/255, then smooth-added to the unfiltered scene. The separate Label 9
multiply uses Spline 63 and the inset rectangle `[18,18,65536,65536]` in Q16.
The existing RPT7 resource and scheduling contracts are unchanged.

The integer filter is a reproducible source-order model, not a claim about
historical driver quantization or full original frame parity. For example,
at local tick 362 the clock yields Q16 phase 68 and over white the Label 9
multiply gives RGB `(2,1,2)`; normalizing by local duration yields phase 67
and `(2,1,1)`. This is a reference-source control, not an automatically
enrolled per-demo CI or delivery target.

Design: [R0][r0] and [R1][r1]. The reusable RGB8 v5 operator landed in
[#360][operator]; [#359][issue] tracks this separate, partial Water reference.

[csl]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl
[pac]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.pac
[r0]: https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7834770615
[r1]: https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7834901694
[issue]: https://github.com/Bateriusz/nodewerk/issues/359
[operator]: https://github.com/Bateriusz/nodewerk/pull/360
[data-notice]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE
[credits]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/fr030_final_readme.txt#L24-L32
[cc-by-3]: https://creativecommons.org/licenses/by/3.0/
