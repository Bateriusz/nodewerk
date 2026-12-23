# Theta: visual-only reconstruction study (#410)

This is a non-shipping editable source study, not a second production target.
Its first change restores the black material on the nine tiled city floors
in Generation 9 (event 36, beats **[320,352)**), and the viewport now
follows the original vertical camera pulses, carries its default point light,
and uses the selected 16:9 display framing. The stock sample used the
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
scheduling. The source pulse breakpoints and their additional
refinements remain editable. They are now combined with the original
three independently keyed position and three rotation curves, rather than
interpolating the old 129-sample base track.

The `campos9c` and `camrot9c` spans are [255424,255900) and [254964,255424).
The source's [nonuniform cubic tangent rule](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L1562-L1603)
and [Euler axes](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_types.cpp#L2692-L2714)
give both the eye and the reflected forward vector. All 17 roll values
are exactly zero; the entire pitch curve stays within ±1/4 turn. Thus a
world-up look-at with the reflected forward direction preserves the source
horizon. The independent cubic keys and their interior stationary points
are included in the sampling intervals. Local refinement uses the complete
eye displacement and forward angle, including quarter-interval probes;
unrelated axes are not forced to share the original source key times.
The resulting eye, aim and attached light share 792 editable knot times.

The authoring limits are 1/1024 world unit (1/64 of a one-source-unit city
feature) and .022° (under a quarter FHD pixel near the optical center,
not a whole-image displacement bound). All 667,827 local integer ticks,
including the terminal knot, were checked using the ordinary key values
staged as binary32 against an independent Hermite-basis and trigonometric
source model. Maximum observed eye-position error: .000725 world unit;
view-direction error: .01809°; isolated vertical pulse interpolation error:
.000255 world unit. This does not claim bit identity with historical SSE
sine/cosine, original real-time frame cadence or hardware. Compared with
the preceding study, t=466830 at FHD changes red at (960,770) from .13433
to .025 and at (1320,800) from .025 to .20437. Pixel (1440,724) remains
.025. All other geometry, materials and screen operations are unchanged.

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

Before the framing correction, in a matched FHD CPU test with the moving camera on both arms, the red channel
on a city block at local tick 168960, pixel (640,900), goes from 0.0642 to
0.1424. On a rail at tick 502873, pixel (1350,650), it goes from 0.3092 to
0.2096; sky (970,300) is unchanged. The ordinary Common attenuation law
and the still-silver surfaces are not original material/lighting parity.

### Framing on a 16:9 display

The direct viewport 980 stores `.6399999857` in both zoom fields; its two
animation stores target rotation and position, not zoom. There is no second
spline-camera input. With flags 3 and the demo player's aspect 2, the
[viewport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L990-L997)
[multiplies only vertical zoom by 2](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1067-L1094).
For the original dialog's **16:9 monitor selection** (not a claim about a
historic run), the [master viewport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/mainplayer.cpp#L203-L225)
is 1920 × 960 inside FHD, centered at (960,540). The horizontal and vertical
angular scales on the full frame are therefore `.64` and `.64 × 2 × 960/1080`.
The ordinary Common camera matches those slopes at a vertical FOV of
**82.62488251°**, instead of 90°. Eye, target, headlight and clock are unchanged.
The original [projection matrix](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_start.cpp#L6785-L6792)
has a depth-dependent raster bias; matching slopes does not reproduce that
bias, clipping, render-target history, or historical output pixels.

After the existing scene and white fades, the original root draws bottom
and top bands 528/527 with `mat.BlackSub`. Its color0 is `0xffffffff`,
its only RGB combiner is `SET COLOR0`, its light mode is off, and blending
is reverse subtract. On the bounded output the bands thus leave zero RGB.
The player's final `PaintHole` masks the outside of its master viewport.
The [control-flow trace](late/README.md#what-the-pinned-demo-player-does-after-beat-592)
identifies these operations separately. The study uses two ordinary subtract
layers for the inner bands and two zero multipliers for the outer black bars,
after the existing fades. At FHD, the outside bars cover `[0,60)` and
`[1020,1080)`; inside them the source bands cover `[60,156)` and `[924,1020)`.
At local tick 0 the CPU renderer therefore gives white at rows 156 and 923
and black at 155 and 924. With only FOV changed, a foreground sample at
local tick 500870, (960,850), changes in red from .26428 to .16498;
(900,800) increases from .12488 to .14304. These are isolated Nodewerk
results for Generation 9. They do not measure other player configurations.

The master keeps the original sample boundaries and two title tracks.
The stock composition format requires an NWAS clock. Its only 24-tick event
has both zero instrument gain and zero velocity; no notes from the original
score or the production marker track are used. This is timing, not music.

### The same final bands in six earlier editable shots

When `prepare.py` stages the study it appends the two source subtractive
rectangles and the outer matte to the **six ordinary Common clip graphs**
below. Open any staged peer in Studio: the new rectangles are the last four
entries in `film → production → screen_layers`; its previous layers and
the scene, camera and clip clock remain editable. Their only additional
change is the original direct focal angle described below.

| Original beats | Original event → gate | Staged peer |
| --- | --- | --- |
| [80,112) | 4 → 698, generation4 | `red_wells.nwgraph` |
| [112,128) | 54 → 1623, cp2a | `interlock.nwgraph` |
| [160,208) | 3 → 828, generation6 | `orbital_transit.nwgraph` |
| [208,224) | 9 → 858, generation7 | `long_runway.nwgraph` |
| [224,288) | 10 → 926, generation8 | `highway_lattice.nwgraph` |
| [288,320) | 5 → 727, generation5 | `generation5.nwgraph` |

Root 534 → 533 → 532 executes the children of 532 in order
523, 522, 531, 526, 525, 524, 529, 530, **528, 527**. Its final two
unanimated layers (project bytes 67772 and 67656) follow the selected
scene **and** the event-gated fades; they are not tied to any one camera.
The pinned 16:9 player's outer matte follows the root. Both stock whole-film
white overlays end before beat 80. The study therefore appends the matte
*after* all existing child layers here; it does not place an ordinary
child matte underneath a later white title, change the master composition,
or apply it to a retained drawing path. No other child is newly framed.

To check the six original event records, blend and rectangles against
the [pinned project](#source-and-observations), run:

    python references/farbrausch/studies/theta/visual/matte_peers.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k

To isolate the **matte only**, the check holds the prior stock lens on both
arms. At each clip's midpoint, FHD CPU samples at x=960 on rows 8, 120,
1000 and 1060 change from nonblack to black; the center sample is unchanged
in all six **in this control**. That is not a stock-to-current center-pixel
claim: the study also changes the lens, which can change the center pixel
of the rendered scene. See the separate lens-only comparison below.
These 208 beats are **already linked**. The matte changes their framing, not
their content coverage or fidelity percentage; it is not an
archived original or native playback comparison. No shipping peer is
rewritten; a changed stock preimage stops preparation before output creation.

### Six direct camera lenses, not six new scenes

The six direct viewports use **different** fixed zooms. In the pinned
demo-player configuration their size-3 requests use the screen target.
Each takes its scene as its only input. There is no second camera spline,
game-camera override, stereo flag or target-aspect override. The saved
parameter blocks predate the optional subwindow fields. The [project
loader](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkkzeug.cpp#L6159-L6212)
constructs the new operator with defaults, then copies the 18 stored
words. The [viewport defaults](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkops.cpp#L2607-L2638)
leave the subwindow at (0,0)–(1,1). All animation stores write to rotation or translation, not
to center or zoom. A pose spline elsewhere in a viewport does not
therefore imply an animated lens.

| Peer | Original viewport → scene | Original ZoomX = ZoomY | FHD stock → study vertical FOV |
| --- | --- | ---: | ---: |
| Red Wells | 697 → 696 | .755 | 45° → 73.374662° |
| Interlock | 1622 → 1619 | .5 | 90° → 96.732921° |
| Orbital Transit | 827 → 826 | 1 | 53.130102° → 58.715507° |
| Long Runway | 857 → 856 | .32 | 47° → 120.729867° |
| Highway Lattice | 924 → 922 | .44 | 57° → 103.933385° |
| Generation 5 | 723 → 720 | 1 | 90° → 58.715507° |

The [viewport's lens setup](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L990-L1094)
multiplies the source vertical zoom by the sector aspect 2. At the pinned
16:9 monitor choice only 960 of 1080 FHD rows are in that viewport.
Thus the full-frame horizontal focal coefficient is `ZoomX` and vertical
is `ZoomY × 2 × 960/1080`. The usual Common vertical camera angle matches
these slopes before the separately ordered screen bands are applied.
All 320 Interlock shots, eight Long Runway shots and the four singleton
shots keep their old eye, target, up, timing, near/far and other fields.
The prior authored scene geometry, role limitations and lighting are
unchanged. This does **not** reproduce the original infinite-far q=1
depth mapping, half-texel shift, retained images or source camera poses.

On the ordinary FHD CPU renderer, holding the matte, pose, objects and
lighting fixed, red at Long Runway local tick 166956, pixel (1190,370),
changes from .016993 to 1; in Generation 5, tick 110000 at (1240,780),
it changes from .358278 to .101660. All six retain black at (1200,120).
These values distinguish the lens in the stock renderer, not historical
pixel identity or six finished scenes. Run `matte_peers.py` against the
pinned project and `verify.py` as shown above to check sources and staged
graphs separately.

## Generation 5: whole-lattice pulse

In final 1.01, event 5 at byte 239032 opens the Gen5 gate 727 over
**[288,320)**; direct viewport 723 draws scene transform 720. Its static
scale, rotation and translation form the identity, but the 15 animation
boxes in the serialized owner at bytes 91716–92331 store a Y offset.
They take original master beat register 15 (not event-local progress),
wrap two phases half a cycle apart, and sample the Y channel of the six-key
linear `echo2` spline. In source units the offset is
`−4 × (E(frac(B/2)) + .3 × E(frac(B/2 + .5)))`. The curve's weak second
pulse and long gap are both intentional. Nodewerk uses `floor(5888*t/1875)`
for the 16:16 beat counter at master sample `t`; the cue starts at
sample 6010435. The existing lattice scale is 1/16, so only the Y
component of object `field` takes the offset divided by 16, around Y = .5.

The staged `generation5.nwgraph` contains an ordinary editable
`transform.position` track. It keeps both integer samples around
the source landmarks; `verify.py` compares the actual typed interpolation
against an independent evaluation at all 667,827 samples including the
terminal key (agreement within 1/8192 world unit, less than .05% of the
existing cube half-edge). This check never reads the linked clock as audio.
The no-motion controls keep the new lens and bands fixed. At FHD local
tick 85435 pixel (495,558) red increases by about .048; at tick 106304
pixel (1377,820) it changes by about .323; the between-pulse control at
93913 is stationary. These are CPU checks on the existing editable scene,
not the original rendering or a Windows run.

Only the lattice transform is linked. The original declares two unlit
material inputs, 731 and 732, but its final MatLink 717 selects all
drawable faces and binds 732, not a material split. The independent
[Gen5 static border and source routing](gen5/README.md) restores only
the original BWRect operand. It distinguishes the live 256² producer
viewport from the still-unverified 128² texture actually sampled by
the source consumer. The stock inspection material and light are not
a substitute for the original target content or material behavior.
No source frames, new linked beats, audio, engine changes or shipping
role changes are added.

## Remaining visual coverage

The [ordinary timeline ledger](../../../../../samples/theta/timeline.json)
lists all 19 intervals to the original 609-beat SoundEnd. The study changes
materials, camera motion and framing **inside** the existing 352-beat linked prefix. It does not extend
the timeline or claim that 352/609 beats are visually faithful.

* Beats 0–160: opening particles/geometry, Wormhole transitions, camera,
  material and light fidelity still need comparison in the original scenes.
  Counterorbit, Grid Cascade and Tripod already have authored work that this
  study preserves rather than replacing.
* 160–288: original particles and optics are incomplete; the highway's
  photographic plane lacks a cleared source. No substitute image is supplied.
* 288–352: Gen9RT event 50 runs backwards underneath Gen5. Its 256/128
  targets, distinct from the direct Gen9 viewport, are not reconstructed.
  The city still lacks the source tower, bridges, pipes, particles and most
  materials. Its bounded sampled motion is not historic raster parity.
* 352–448: Gen10's image writer and its switched successor require
  reference-backed current/previous target and initialization semantics. The
  [Gen10 input study](gen10/README.md) restores two distinct feedback
  panels, the separate static canal wall/checker, and the original fixed
  writer camera/light and separate direct-viewer camera input; none is a substitute for the missing feedback frame.
* 448–592: the [late floor study](late/README.md) restores the source torus
  geometry, UV and static square-wave input for [448,512); its animated
  material, the retained receiver, lights and closing credits are not linked.
* 592–609: the [original terminal control flow](late/README.md#what-the-pinned-demo-player-does-after-beat-592)
  establishes black RGB in the pinned demo-player source, not a measured
  archival run. No frozen texture, held shot, or black padding was added.

The source white grid 956 → 963 → 973 is a double-sided 8 × 24 flat mesh
at (−32,2.008,−40), separate from the tower's checker material. It is not
a thin box. The existing Common finite-patch and finite-receiver inputs
reject `screen_layers`; the current unlit-UV route also rejects moving
position/target tracks, while the point-light receiver route rejects the
layers. The stock postlight mode likewise cannot coexist with those layers.
This prevents using them as drop-ins here. A retained scene could own a
new draw/geometry/material directory and ordered passes, but must also
preserve the existing city, animated camera/light and fades: a standalone
retained mesh is not a replacement for the master cue. Any relaxation of
those renderer contracts requires a separately reviewed shared design.

There is no full-film visual match, Windows artifact, physical GPU result,
audio reconstruction, or production/qualification-route change in this study.

### Ten source-clock subtract transitions in the assembled study

The default staging command at the top now includes the original 8-bit
subtraction codes, at their actual ticks on the 48 kHz authored clock. Open
the generated **master** in Studio. In Counterorbit, Grid Cascade and Tripod
edit the retained renderer’s `screen_layers`; in Red Wells, Interlock and
Orbital Transit use `film → production → screen_layers`. The latter three
use ordinary step tracks. The retained reader accepts linear tracks only:
each constant plateau therefore ends on the sample before its next code;
no representable integer sample lies inside the single-tick transition.
Red Wells reproduces the previously separate graph byte-for-byte. The
existing subtract pass is changed in place; no second pass is appended.
The silent clock, titles, geometry, material inputs and 13 clip boundaries
are unchanged. Shipping inputs and shared engine files are not changed.

The [existing ledger](../../../../../samples/theta/timeline.json) identifies the
ten original event records (17,18,16,15,72,71,75,74,77,76); gate 529 raises
the stored byte, gate 524 lowers it. The authored clock maps an absolute
sample to the truncated 16:16 beat counter. The layer uses the original
two-beat event phase and the byte store, not interpolation between
rounded sample endpoints. On 417,390 active samples the stock
screen-layer reader matches the independent binary32/event-record model;
the prior linear endpoints differed by a byte on 1,392 of those samples.
This proves an effect channel, not all pixels in those frames.

To replay from the repo root after staging the study:

    python references/farbrausch/studies/theta/visual/verify_subtract_keys.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k PATH/TO/STAGED/theta.nwgraph

The credit, license and source configuration above apply. See
[remaining whole-film visual dependencies](THETA-VISUAL-GAPS.md).
