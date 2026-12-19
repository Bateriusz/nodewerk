# Theta generation9 perimeter and base camera

Open [generation9.nwgraph](generation9.nwgraph) independently. This is the
first geometry subset of event 36, beats [320,352). It adds four perimeter
walls and two sampled tracks. The assembled presentation still ends at 320.

Adapted from Farbrausch's [fr-038: theta, final 1.01](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k)
(SHA-256 `abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48`).
The [credits and attribution](../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content)
apply to this adaptation under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).

## Source and conversion

On page index 15, Cube records at byte offsets 118876 and 118984 have
flags 15. Mesh_Cube in genmesh.cpp lifts the unit cube by half a unit
before applying SRT when bit 4 is set. The dimensions (192,40,8) and
(8,40,240) therefore put their centres at (0,21,124) and (100,21,0).
Multiply at 121660 takes two copies starting at identity with a half-turn
around Y between them. The result feeds Add 977 and identity Transform 978.
The four stock box instances use reflected X and a uniform world conversion
of 1/16. Their Y limits are 0.0625 and 2.5625.

Direct viewport 980 at 123060 feeds generation9 at 124124. For each
i from 0 to 128, evaluate campos9c and camrot9c at i/128 with the cubic
KSplineChannel evaluator in kdoc.cpp. Convert position as above. Convert
rotation from turns to radians and add the X-reflected forward vector
(k in sMatrix::InitEuler in _types.cpp) to position for the target.
Interpolate both tracks linearly between quarter beats. Local 48 kHz ticks
are ceil((320 + i/4) × 480000/23) − 6678261, ending at 667826.

Event 50 instead runs generation9rt to beat 320, with phase 0.5 to 0.
Viewport 979 feeds Color 982 and the nested targets rt.g5 (256 square)
and rt.g5s (128 square) used by the earlier material path. This graph
does not manufacture a texture for that separate pass.

## Remaining work

The repeated city components, tower, pipes and particle branches are missing.
Lights and the silver surface are inspection settings. The BWCityRectFB
material, layered camera modulation, roll about the view axis, projection
matching, flashes 37 and 79, and score remain open. No visual match,
audio synchronization, runtime package or hardware qualification is claimed.
