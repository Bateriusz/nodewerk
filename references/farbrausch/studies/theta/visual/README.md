# Theta: visual-only reconstruction study (#410)

This is a non-shipping editable source study, not a second production target.
Its first change restores the black material on the nine tiled city floors
in Generation 9 (event 36, beats **[320,352)**), and the viewport now
follows the original vertical camera pulses and carries its default point light. The stock sample used the
same silver inspection material on the floor, walls and buildings.

From the repository root, stage the existing 13 clips with a silent clock
in a **new** directory; for example, on Windows PowerShell:

    python references/farbrausch/studies/theta/visual/prepare.py "$env:TEMP/theta-410-visual"
    python tools/nodewerkc.py validate "$env:TEMP/theta-410-visual/theta.nwgraph"

Open the generated `theta.nwgraph` in Studio or open the
[standalone Generation 9 scene](generation9.nwgraph) directly. To edit the
floor, change material `black_floor` on object `ground_0` in the `film` node.
The [focused check](verify.py) also runs the stock master validation,
CPU reference crops and timing-wire metadata checks; it does not render or compare sound:
`python references/farbrausch/studies/theta/visual/verify.py`.
The original [production master](../../../../../samples/theta/theta.nwgraph)
and its enrolled inputs remain unchanged.

## Source and observations

Adapted from Farbrausch's [fr-038: theta, final 1.01](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k)
(SHA-256 `abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48`).
The [credits and attribution](../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content)
apply to this adaptation under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).

In the final project the direct viewport chain is 981 → 980 → 978 → 977.
Its city branch 976 → 966 → 958 → 951 loads `mesh.citycomp` (1096 → 1094).
Within it, SetMaterial 1090 (byte 133948) connects floor Cube 1085
(byte 133196, size 64 × 1 × 80) to `mat.Black` (164, byte 17952).
All seven material links are empty; color word 28 is `0xff000000`.
The existing [3 × 3 placement and conversion](../../../../../samples/theta/README.md#generation-9-city-320352)
are unchanged. The other 32 city object records, both Screen ramps and the clip bounds
remain unchanged.

In the initial material-only study, with the stock FHD CPU renderer, pixel (960,840) at local tick 83479
(master tick 6761740) changes from RGB (0.06497,0.07479,0.08343) to
(0.025,0.025,0.025). Two later floor samples give the same result; a
plinth pixel and a sky pixel stay unchanged. Zero authored RGB is not a
claim of zero output radiance: Common adds an ambient pedestal of 0.025.
No final-original pixel comparison or native playback acceptance is claimed.

### Source camera pulse

At root 534 → 533 the frame beat is saved to register 15. Event 36 replaces
register 0 with its own normalized phase `p`. Viewport 980 (byte 123060)
stores `camrot9c(p)` unchanged and subtracts a vector multiplied by
`(0,-1,0)` from `campos9c(p)`. Thus **only Y** receives the following
addition before the existing 1/16 world conversion:

    E(frac(B/2)) + 0.3 * E(frac(B/2 + 0.5)) + 8 * p * S(frac(B/8))

`B` is the frame beat, not the normalized event phase. `E` and `S` are
the Y components of the original linear splines `echo2` and `stompecho`.
Their final-project byte intervals are [251388,251584) and [254732,254964).
At master sample `t`, map to 16:16 beat `floor(5888*t/1875)` for the
48 kHz authored clock. This is not a measurement of historic sound-device
scheduling. The 129 existing eye/target knots remain; both tracks now have
357 editable linear knots including both spline families' breakpoints and
refinements for the product with event phase. Both translate together:
the inherited viewing direction, fixed up and lens are not corrected here.

At local ticks 168960 and 502873 the additional lift is about 0.134 and
0.376 world units. Across all 667,827 local ticks the largest measured
difference between the baked eye (or target) lift and its source binary32
model is less than 0.00026 world units. This bound is for the **additional
vertical motion**, not the base cubic position, roll or original pixels.
To rebuild an independent graph copy with the licensed submodule initialized:

    python references/farbrausch/studies/theta/visual/source_camera.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k rebuilt.nwgraph
    python references/farbrausch/studies/theta/visual/source_camera.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k rebuilt.nwgraph --check

### Source light, independent of the motion test

The pinned [demo-player configuration](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/player_demo/demo_config.hpp#L13-L16)
uses `sPLAYER=1`, `sINTRO=0`. The [viewport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1137-L1172)
resets the scene's jobs on entry. The 179 reachable records from direct scene 977 contain no
`Scene_Light` operator (class 0xc4). Its particle emitter/system (960/961)
and material-animation scene nodes (970/971) do not submit lights. The viewport therefore submits its ordinary fallback
light at the camera eye: a point with color `0x78787878`, gain 1,
range 32 and flags 0 (unshadowed). RGB is 120/255, see
[`InitColor`](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_types.hpp#L937).
After the same 1/16 spatial conversion the range is 2. This replaces the
two static blue/orange 14-unit inspection lights. The point light's
editable position keys are identical to the eye track; no frozen position
or camera-specific engine operator is used.

In a matched FHD CPU test with the new camera on both arms, the red channel
on a city block at local tick 168960, pixel (640,900), goes from 0.0642 to
0.1424. On a rail at tick 502873, pixel (1350,650), it goes from 0.3092 to
0.2096; sky (970,300) is unchanged. The ordinary Common attenuation law
and the still-silver surfaces are not original material/lighting parity.

The master keeps the original sample boundaries and two title tracks.
The stock composition format requires an NWAS clock. Its only 24-tick event
has both zero instrument gain and zero velocity; no notes from the original
score or the production marker track are used. This is timing, not music.

## Remaining visual coverage

The [ordinary timeline ledger](../../../../../samples/theta/timeline.json)
lists all 19 intervals to the original 609-beat SoundEnd. The study changes
a material **inside** the existing 352-beat linked prefix. It does not extend
the timeline or claim that 352/609 beats are visually faithful.

* Beats 0–160: opening particles/geometry, Wormhole transitions, camera,
  material and light fidelity still need comparison in the original scenes.
  Counterorbit, Grid Cascade and Tripod already have authored work that this
  study preserves rather than replacing.
* 160–288: original particles and optics are incomplete; the highway's
  photographic plane lacks a cleared source. No substitute image is supplied.
* 288–352: Gen9RT event 50 runs backwards underneath Gen5. Its 256/128
  targets, distinct from the direct Gen9 viewport, are not reconstructed.
  The city still lacks the source tower, bridges, pipes, particles, exact base camera/roll
  and most materials.
* 352–448: Gen10's image writer and its switched successor require
  reference-backed current/previous target and initialization semantics.
* 448–592: the [late floor study](late/README.md) restores the source torus
  geometry, UV and static square-wave input for [448,512); its animated
  material, the retained receiver, lights and closing credits are not linked.
* 592–609: the [original terminal control flow](late/README.md#what-the-pinned-demo-player-does-after-beat-592)
  establishes black RGB in the pinned demo-player source, not a measured
  archival run. No frozen texture, held shot, or black padding was added.

There is no full-film visual match, Windows artifact, physical GPU result,
audio reconstruction, or production/qualification-route change in this study.
