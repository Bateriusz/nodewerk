# Debris opening · first three clothes passes

Play the opening of `debris-village-study.nwgraph` or open the child
`intro-clothes-01.nwgraph` directly in Studio. The study deliberately cuts
from beat 48 to 784 without simulating the intervening 736 beats.

Adapted from [Farbrausch, fr-041 Debris](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/debris_9241.k)
([credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)). The original base
document blob is `c325456c7fd64acc471aae210107ad9aaa168f01`.

Event 25 on lane 13 covers [0,16) at 196 BPM. Store 11420 feeds viewport
11417 with scene 11413 → 11408 → s.clothes.lines (15867) and spline 11412.
Event 41 on lane 13 covers [16,32). Store 11421 (cam.clothes02) feeds
viewport 11418 with scene 11415 → 11409 → the same s.clothes.lines and
spline 11414. Both viewports use the same settings. The second spline's
two active mode-0 keys at unit zoom have these source coordinates and
Euler angles in turns (rounded here).

| Time | Eye (x, y, z) | Rotation (x, y, z) |
| --- | --- | --- |
| 0 | −8.010925, 30.456652, −34.159218 | 0.05531918, 0.06057013, 0 |
| 1 | −8.529885, 14.403615, −3.049126 | −0.15481278, 0.10642897, 0 |

Event 42 on lane 13 covers [32,48). Store 11419 (cam.clothes03) feeds
viewport 11416 with scene 11411 → 11407 → s.clothes.lines and spline
11410. Its mode-0, unit-zoom keys use the same coordinate basis.

| Time | Eye (x, y, z) | Rotation (x, y, z) |
| --- | --- | --- |
| 0 | −21.936417, 55.816360, 23.454079 | 0.024, 0.412, 0 |
| 0.5 | −19.842079, 53.782909, 1.076348 | 0.078, 0.219, 0 |
| 1 | −17.472738, 45.849457, −11.276383 | −0.048, 0.116, 0 |

The third pass follows the two Hermite segments with zero tension and
continuity. The middle tangent uses both adjacent keys. See
[BlobSpline::Calc](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genblobspline.cpp#L203-L259)
and [sHermite](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_types.cpp#L172-L233).

For each spline the graph samples its Euler path into 128 linear eye/aim
intervals with midpoint-held up vectors. The switches at beats 16 and 32 are cuts.

The source enables Buzz timing. Integer division of 60 × 44100 by 196 × 8
gives 1687 samples per eighth beat. Beat 16 starts at source sample 215936,
so its first 48 kHz tick is ceil(215936 × 48000 / 44100) = 235033. Beat 32 starts
at sample 431872, tick 470065. The second pass therefore lasts 235032
ticks. Beat 48 starts at sample 647808, tick 705098. The third pass lasts
235033 ticks. The standalone and linked graphs use the same local duration. Eye coordinates use
(-0.255 x, 1 + 0.255 y, 5.1 + 0.255 z) in the existing greet-04 basis.
The zoom-1 framing uses a centered 2:1 crop within the 16:9 canvas.

The 336 static capsules and adapted rope material are taken from the shared
line branch in greet-04. They approximate the camera-facing ribbons. The
black background isolates these passes. Buildings, the simultaneous title
camera 1158, scripts 80/111/110, spline.test 21687, noise, remaining fades,
compositing and audio are outside this component. In [32,48), the missing
concurrent roots are cam.code.05 (1155), e.script00 (80), e.scr.0.03 (112)
and e.ipp.01nn (10474). Event 113 e.ipp.01 (10452) is disabled.
No whole-intro or visual parity claim.

## First-beat blackout (source event 80)

The opening camera and its geometry run from tick zero, **under** a final
black layer. Enabled event 80 on lane 11 calls `fadeout` (store 663) over
the half-open beat interval [0,1). Its event interval is [1,1], so its
local output time remains one throughout; this is a hold, not a gradual fade.
The independent later greeting fade, event 133 on lane 7, uses that same
store with different times. In Demo 664 the 53rd and last operand is 663.
The source chain 663 → Layer2D 610 → Viewport 609 / MatHack 608 uses
material 584. The full-screen layer selects black for RGB, and the animated
alpha register is fully opaque at event time one. See the
[material, blending and execution-order analysis](README.md#source-fade-event-663-display-rgb-overlap-and-saturated-black-plateau).

The existing editable `screen_layers` display multiply holds black on
[0,14690), then uses the identity factor. Beat one begins at source sample
8 × 1687 = 13496, so the first eligible 48 kHz tick is
ceil(13496 × 48000 / 44100) = 14690. Tick 14689 is still black; at
14690 the underlying camera is already at its own tick 14690, not
restarted. This adds no clip, timing offset, shader contract or audio;
it does not recreate the missing background, typography or the later cuts.

## The two-to-one picture on a 16:9 output

The original [player](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/mainplayer.cpp#L203-L222)
centers a 2:1 master viewport, assigns it to the overlay and render-target
managers and clears the *whole display* black before executing the demo
([setup and clear](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/mainplayer.cpp#L489-L543)).
The [overlay display target](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L636-L651)
uses that master rectangle. The existing camera lens preserves the interior
rays, but did not stop the ropes being painted outside the picture.

Two editable, constant black display-multiply bands now restrict only this
child’s **color** to the source aperture. They do not crop or rescale the
image, change camera motion, clip depth or extend the opening. The graph's
first-beat hold is unchanged. The production has no title on this interval;
the bands are in this child, not applied as a global overlay on later cues.
At all three supplied profiles the first picture row and first bottom-bar
row are respectively **60 / 1020**, **80 / 1360**, **120 / 2040**. The bounds
are half-open: row 60 is picture at FHD; row 1020 is black.

[Run the portable check](../../references/farbrausch/studies/debris/check-opening-aperture.py)
to compare both sides of those boundaries, using the same real rope hits with
and without the bands at the cuts for each camera. This tests the editable
master’s first child and the three production shader profiles, not an original
frame capture or a Windows player run.
