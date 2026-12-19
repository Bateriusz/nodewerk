# Debris opening · first two clothes passes

Play the opening of `debris-village-study.nwgraph` or open the child
`intro-clothes-01.nwgraph` directly in Studio. The study deliberately cuts
from beat 32 to 784 without simulating the intervening 752 beats.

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

For each spline the graph samples its Euler path into 128 linear eye/aim
intervals with midpoint-held up vectors. The switch at beat 16 is a cut.

The source enables Buzz timing. Integer division of 60 × 44100 by 196 × 8
gives 1687 samples per eighth beat. Beat 16 starts at source sample 215936,
so its first 48 kHz tick is ceil(215936 × 48000 / 44100) = 235033. Beat 32 starts
at sample 431872, tick 470065. The second pass therefore lasts 235032
ticks. The standalone and linked graphs use the same local duration. Eye coordinates use
(-0.255 x, 1 + 0.255 y, 5.1 + 0.255 z) in the existing greet-04 basis.
The zoom-1 framing uses a centered 2:1 crop within the 16:9 canvas.

The 336 static capsules and adapted rope material are taken from the shared
line branch in greet-04. They approximate the camera-facing ribbons. The
black background isolates these passes. Buildings, the simultaneous title
camera 1158, scripts 80/111/110, spline.test 21687, noise, fade, compositing and audio are outside
this component. No whole-intro or visual parity claim.
