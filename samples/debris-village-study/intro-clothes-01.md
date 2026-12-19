# Debris opening · first clothes pass

Play the opening of `debris-village-study.nwgraph` or open the child
`intro-clothes-01.nwgraph` directly in Studio. The study deliberately cuts
from beat 16 to 784 without simulating the intervening 768 beats.

Adapted from [Farbrausch, fr-041 Debris](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/debris_9241.k)
([credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)). The original base
document blob is `c325456c7fd64acc471aae210107ad9aaa168f01`.

Event 25 on lane 13 covers [0,16) at 196 BPM. Store 11420 feeds viewport
11417 with scene 11413 → 11408 → s.clothes.lines (15867) and spline 11412.
The two active mode-0 keys span the unit interval. The graph samples their
Euler path into 128 linear eye/aim intervals with midpoint-held up vectors.
The source enables Buzz timing. Integer division of 60 × 44100 by 196 × 8
gives 1687 samples per eighth beat. Beat 16 starts at source sample 215936,
so its first 48 kHz tick is ceil(215936 × 48000 / 44100) = 235033. The
standalone and linked graphs use the same local duration. Eye coordinates use
(-0.255 x, 1 + 0.255 y, 5.1 + 0.255 z) in the existing greet-04 basis.
The zoom-1 framing uses a centered 2:1 crop within the 16:9 canvas.

The 336 static capsules and adapted rope material are taken from the shared
line branch in greet-04. They approximate the camera-facing ribbons. The
black background isolates this pass. Buildings, the simultaneous title
camera 1158, script 80/111, noise, fade, compositing and audio are outside
this component. No whole-intro or visual parity claim.
