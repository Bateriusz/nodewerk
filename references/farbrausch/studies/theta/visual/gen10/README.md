# Gen10: original editable inputs without feedback execution

Event 0, `generation10` 1175, starts at beat 352 (sample 7,346,087)
and ends at beat 416. This is a set of **stock operator inputs**, not
a Gen10 cue. In particular it contains no image of an earlier frame.

[inputs.json](inputs.json) can be edited directly. Each named value is
a complete ordinary recipe for the component indicated below. Coordinates
are in original units. The [pinned final project][project] has SHA-256
`abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48`.

| Component | Original ownership | What the existing Nodewerk reader consumes |
|---|---|---|
| `writer_panel` | Grid 1114 → MatLink 1116 → mesh transform 1121 → add 1136 → scene transform 1152 → viewport 1155. | Independent two-sided 1 × 1 grid, flags 3, 4 triangles, mirrored U on the other side. Material 1164/pass 0. |
| `direct_panel` | Grid 1115 → MatLink 1117 → mesh transform 1122 → add 1133 → scene transform 1146 → add 1154 → direct viewport 1156. | A separate four-triangle assembly, not a second draw of the writer owner. Material 1165/pass 0. |
| `canal_wall` | The two loads 1124/1123 both name `scene.generationcanal` 1367. Cube 1349 → MatLink 1358 → UVProjection 1361 → ShadowEnable 1363. | A 6 × 1 × 1, bottom-origin box (flags 15), 26 quads/52 triangles. Cubic position-derived UVs use the stored scale .2500000298023224 and Y offset .5 **before** the outer scene transform. 1363 clears each original face's shadow-use flag; it is not an invisible wall. Local stock range 433/pass 0 identifies the checker material; it is not a shadow implementation. |
| `canal_checker` | Bitmap 362, ten ordered GlowRects 365…414, RotateMul 419, store 426, named texture on material 433. | A full 1024 × 1024 procedural `nw.texture.channels15@4` source: opaque black, alternating white/black stamps, actual asymmetric first center, then both original clamped additive copies. Normalized XY/half-extents, turns, tint and fade remain editable. This **static wall texture** is not the 512 × 512 temporal target. |
| `writer_camera` | Fixed viewport 1155 and the sole explicit light 1365 in its reachable scene. No camera spline input, animation store or ambient operator. | The ordinary fixed-producer camera record reads eye (−98,2.5,0), yaw .75 turn, authored near/far fields .125/4096, angular scales .95200002 and 1.90400004. Its single point slot holds the actual explicit source light, **not** the original fallback: world (−145.25,5,0), ARGB 0xffffcbcb, gain .980000019, range 18, no shadow. No generic lit stock palette is substituted for the source materials. |

The three mesh values target `nw.mesh.assembly@2`. Both panels have
source scale (65,1,48.75), yaw −.25, X translation 2.5, followed by the
scene's roll −.25 and translation (−160,5,0). After this chain each spans
X=−160, Y=[−21.875,26.875], Z=[−32.5,32.5]. The wall spans
X=[−164,−132], Y=[−1,0], Z=[−2,2]. The original tube and gated tetra
geometry in the canal are separate owners, not folded into the wall.
The direct viewport also has other objects and an animated camera; it
does not inherit the fixed writer view. In particular, at nominal depth 62
the panel's continuous projection in a 512-square writer spans approximately
X=[128.25,383.75], Y=[64.37,447.63]. This is a footprint before occlusion,
not proof that those pixels reach the target. Light 1365 is at positive
depth 47.25 and only 2.5 units above the view center. Its center lies
inside the fixed frustum and gain exceeds 1/255, so the pinned player's
[light-admission test][light] does not remove its only explicit job.

The two near/far numbers are original **input fields**, not D3D9 depth
parity: the [pinned perspective matrix][projection] intentionally uses
q=1 (infinite far) and a half-texel shift, whereas the fixed stock producer
encodes a finite near/far projection.

### The direct viewer, separately from the writer

[direct-rig.json](direct-rig.json) contains ordinary editable camera and
point-light inputs for direct viewport 1156 in event 0. No object or
substitute texture is included. The original viewer uses two independent
XYZ stores: event time → `campos10a` (6/8/3 nonuniform cubic keys) at
[256168,256360), and event time → `camrot10a` (3/3/3) at [256040,256168).
Yaw remains .75 turn and every source roll key is zero; the complete
pitch hull stays inside ±.25 turn. A world-up look-at thus preserves
the horizon. Common coordinates are (−X,Y,Z)/16, the same conversion
as the existing Gen9 direct study. The lens uses the source direct zoom
1, aspect 2 and the pinned 16:9 player setting: full FHD vertical FOV
58.715507°. The stored .125/4096 near/far fields become .0078125/256;
there is **no claim of historic depth or half-texel equivalence**.

The camera's 117 editable knot times include the independent source
knots and cubic extrema. At local sample 0 the eye is approximately
(−.17856,15.87594,.06250); by sample 1,335,652 it approaches
(8.125,.15625,0) facing +X. The bound is 1/1024 world unit (1/64 of
one original source unit) and .014° (under a quarter central FHD pixel
at this lens, not a whole-image error bound). Across **1,335,654**
integer samples including the terminal knot, maximum observed eye error
was .000776 world unit and direction error .003647° against independent
Hermite-basis and trigonometric equations with binary32-staged input keys.
No source frame was rendered by this comparison.

The six original unshadowed point light operators yield eleven **candidate
jobs**, not eleven guaranteed visible contributions: three transforms of
1134, four of 1135, and the independent 1148, 1150, 1153 and 1365.
The source [scene repeat][repeat] submits the unshifted first instance,
then accumulates each translation; positions, individual ranges, RGB
and gains are kept apart. The demo player retains up to 16 jobs after
frustum, projected-bound and importance processing. It is not the game's
four-light configuration. Common's source-point receiver list caps eight
per surface, but that is not a reason to drop three jobs arbitrarily.

One discriminating case: at local sample **667826**, six input spheres
pass the original camera's initial five-plane frustum test (1148,
three 1134s, 1153 and 1365). At the source wall's upper-face center
(−148,0,0), only 1365 is in range: distance about 5.706, range 18.
The same point is inside the direct frustum. A surviving (or rejecting)
plane is checked across the possible inverse-viewport shifts; none of
these classifications depends on the prior target's dimensions. This is a geometric
receiver control, not a measured visible pixel, a complete per-surface
assignment, or a proof that no other receiver ever needs more than eight.
A stock Common scene-reader fixture admitted the shot and all eleven
separate light definitions using ±32 study bounds; no scene was rendered
or mixed into this input. The Gen10 feedback materials and the original
pass/geometry ownership still prevent a full playable scene here.

    python references/farbrausch/studies/theta/visual/gen10/direct_rig.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k --check-all

### Gen10b: the direct tunnel travel camera [416,448)

[travel-camera.json](travel-camera.json) contains the independently
editable eye and look-at tracks of viewport **1186**, not the earlier
1156 receiver, not the nearby 1187 viewport that writes
`rt.g10finale` through 1193/1195, and not the 1204 viewport in the
`rt.g10roehre` writer. In final 1.01, event **40** (bytes
[242880,242996)) enters Event 1176 → Load 1169 → Store 1201
(`scene.g10rohrtravel`) → Select 1196; the direct branch is 1192 → 1186. Its 16-box program at
[143744,144464) reads the local event phase. The named source splines are
`campos10r` with 4/9/8 X/Y/Z cubic keys ([256536,256760)) and
`camrot10r` with 7/6/2 pitch/yaw/roll cubic keys ([256360,256536)).
Read the events on the original 16:16 beat counter at 48 kHz, from
master sample **8,681,740**. The cubic axes' control times remain
independent; the bound on source pitch stays strictly within a
quarter turn and every source roll key is zero.

This is not a continuous X spline. For sampled source spline output
`x`, the animation computes `−130 − 32 × frac((x + 130) / 8)`.
Y and Z are stored separately from another unwrapped lookup at the
same event phase. With the existing Common coordinate conversion
`(−X,Y,Z)/16`, reflected world X moves across a two-unit span
before each wrap. All **56** crossings have paired adjacent integer
keys, rather than a slow interpolation across the jump.
For example at local samples 225041/225042 the eye's X is
10.124990463/8.125011444; Y and Z do not jump. This does not claim
a step guarantee at fractional sample times.

The 497 editable key times preserve the cubic landmarks and the
sampled resets. The stock compiler admits the actual camera bank
through an unchanged-duration temporary fixture, and the stock
camera selector exercises both sides of each reset. Independently
evaluating the original [cubic arithmetic][spline] and [wrap
operation][ramp] at all **667,827** integer samples (including the
terminal key) gives max eye error .000847 world unit and max
direction error .011025°. Bounds are 1/1024 world unit (one
2048th of the two-unit wrap) and .014° (under a quarter central
FHD pixel at this nominal lens). These are camera-input comparisons,
not a scene render. The stored FOV 58.715507° matches only the
nominal source slopes (Zoom 1, sector aspect 2 and a 960-row
viewport inside 1080); Common still uses the original .125/4096
input depths converted to finite .0078125/256 and does not
reproduce the old half-texel shift.

No tunnel geometry, shadow/light route, original 512² target content,
or frame is substituted. The direct branch visits Crashzoom 1192,
but the pinned [demo-player overlay pool][travelpool] returns a
null-bitmap sentinel and [Blend4x][travelblend] draws nothing for
that input. This is not a finding about the archived executable.
The camera is not wired into the linked master or an ordinary
shipping sample.

    python references/farbrausch/studies/theta/visual/gen10/travel_camera.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k --check-all

### Gen10b: two canal wall instances and the separate panel

[travel-geometry.json](travel-geometry.json) keeps the actual two canal
wall instances and the vertical moving image panel for the same
**[416,448)** direct shot. Add 1183 visits 1180 before 1179. Both
contain loads of the same original canal Store 1367. Instance 1180
places the wall through a quarter turn about Z and translation
(−160,5,0); 1179 uses the same turn and (−192,5,0). Their static
wall operand is the same six-section Cube 1349 and its existing
cubic UV operation and checker owner 433/pass 0. UVs are formed
before the two scene transforms. The 26 source quads in each
instance remain distinct (104 triangles total) and share the
existing static checker recipe. Original 1363 disables shadow use
on the wall; these editable meshes do not implement a shadow pass.

On the 1179 arm, Add 1173 appends the different Grid 1161 → MatLink
1162 → mesh transform 1166 → animated SceneTransform 1167. The
panel has two separately wound faces, four triangles and source
material 1165/pass 0. The source [animation interpreter][panelvm]
zeroes its spline temporary, and the [vector initializer][panelvec]
sets W to zero; the three-channel lookup does not write W. Thus
the saved two writes compute local X = `−campos10r.w + 2.5 = 2.5`
and local Z = `campos10r.z`. The latter is exactly the same Z lane
and event phase as viewport 1186, **not** the wrapped camera X or
the earlier Gen10a placement. The turn in 1179 maps that fixed X
offset to Y and preserves Z. In Common world coordinates the
panel's plane is X=12, Y spans [−1.5234375,1.5234375], and Z spans
the shared camera Z plus or minus 2.03125.

The file contains two independently admissible `nw.mesh.assembly@2`
recipes. Both store coordinates relative to the **same** original
source origin (−160,0,0): the raw source X positions exceeded the
stock retained [finite ±128-position contract][meshbound]. Subtracting
that common origin is a rigid coordinate change, not clamping,
rescaling, dropping triangles, changing UV or moving camera resets.
The verifier restores the recorded origin before converting to
R13's reflected Common world units. The small panel-animation
reference names the separately editable R13 camera Z; it is not
a retained renderer shader or a new engine-level graph binding.

The stock compiler accepts both exact geometry payloads separately in
temporary admission fixtures, with material IDs and the expected 104 wall triangles/312 indices
and 4 panel triangles/12 indices preserved. Against the actual R13 camera, at
local tick 0 the FHD pixel-center rays (959,650), (959,607) and
(859,580) intersect respectively the first wall's top, the second
wall's top, and the panel. With the selected wall omitted its ray
reaches the panel; without the panel its ray misses. At tick 180000
the ray (379,540) meets the moving panel at X=12, Z≈−2.053108; the
frozen-Z and omitted-panel controls miss all three meshes. The
discriminating ray (859,580) meets the panel at Z≈−.405658. Mirroring
the X handedness incorrectly reaches its positive-Z side instead.
At tick 180000 the mirrored ray (1540,540) meets both the moving and
frozen panels at Z≈+1.169239; it does not distinguish their motion.

The probe captures the stock [Common CPU primary ray][cpu-ray]
before scene intersection, which agrees with the [Common shader's
source convention][shader-ray]: zero-based raster coordinates at
(x+.5,y+.5), right = forward × up, corrected up = right × forward.
The triangle vertices and independent reference planes agree on
the intersections. This verifies ingredients and coordinate
conventions only, **not** rendered pixels, native shader execution,
final visibility, or interactions with other scene geometry.

The wall checker is not a substitute for the panel's named 512²
`rt.g10roehre` dependency. The stock validation fixtures exercise
the bounded mesh route with one material/pass each and their own
camera, not that combination of two original texture roles and
the true discontinuous camera. The tube meshes, tetra animation,
lighting, temporal inputs and actual render ordering are still
outside this proof. No targets, pixels, historical build behavior,
linked master interval or shipping role are added.

    python references/farbrausch/studies/theta/visual/gen10/travel_geometry.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k --engine references/farbrausch/fr_public/werkkzeug3

### Gen10b: the moving writer and the link boundary

[travel-writer.json](travel-writer.json) adds the actual writer operands
missing from the direct study. In event 40, Select 1196 runs Load 1189
before Crashzoom 1192. The load resolves Store 1215, which owns target
writer 1209 → viewport 1204. Writer and direct reader 1186 are different
views of the same original canal Store 1367. The earlier event 0 writer
1158 uses the same named 512² target via a **different**, fixed viewport
1155. The separate event 49, **[448,449)**, runs 1200 → 1195/1187 for
the 1024² `rt.g10finale` and also calls the 512² writer through Load
1197. It is not a second output of event 40.

1204 has three animation boxes. The writer camera loads the event-local
phase, evaluates `campos10r`, then stores Y/Z (mask 6 at position word
6) while X stays −98 and angles stay (0,.75,0). It does not wrap its X
or inherit the direct camera's rotation. Grid 1178 → MatLink 1182 →
mesh transform 1188 → animated SceneTransform 1190 is also a separate
writer operand, in material 1164/pass 0. Its local X remains 2.5
because the three-channel lookup leaves W zero; its unwrapped Z comes
from the same source lane as the writer eye. This is the same equation
as 1167 but does not alias that direct panel or material. The quarter
turn at 1199 preserves Z, so the writer's panel center follows the
writer eye horizontally. At local sample 180000 the writer's Y/Z are
about (−1.27086,−5.78365), not the fixed Gen10a (2.5,0).

The editable camera, four-triangle grid and cubic Z affine retain the
same rigid origin (−160,0,0) as the prior geometry inputs, in original
units. The fixed X in this rebased camera is 62. The JSON retains both
original viewport fields `.125/4096`; the stock pose bank encodes the
eye, near input and nominal `.95200002/1.90400004` slopes, not a far
input or verified depth/half-texel behavior. The same editable Z lane
feeds both the writer camera and its separate stock affine ingredient.
The exact integer phase uses ratio 5888/1875, remainder 1370, offset 2, span
2,097,152, at original sample 8,681,740. All 667,827 samples including
the terminal guard use the same phase as the direct study. The one
canal lamp is the rebased original explicit 1365, not a light selected
by a new visibility proof. The static canal checker remains the
independently authored source input in [inputs.json](inputs.json).

**No linked Gen10b leaf yet.** The writer grid samples
`rt.g10roehre` itself using 1164; the direct panel samples the same
named target with 1165's distinct `0xffc8c8c8` tint. Both panels use
UV0, depth test/write and no framebuffer blend. Neither role can use
the canal checker instead. In the [checked-in player path][rt], the
target wrapper switches the master viewport and runs the inner draw
before returning to the direct branch. This does not tell us the
sampled texture's initialization, whether the writer reads distinct
prior storage, the exact resolve visibility, or the archived build's
behavior. In particular the 416 transition is not evidence of
allocation or a fresh black image: the preceding source event names
the same target. This upstream dependency is distinct from the ability
to consume a finished same-frame image.

The stock `nodewerkc validate` admits a real Generation9 peer through
an isolated master and admits the separate stock FrameColor fixture as
an authoring-only graph. Linking that same fixture (matching the
isolated master duration) refuses explicitly at the composition's
[FrameColor boundary][writer-link]. The fixture has no editable producer
geometry or writer self-read input and is not a Theta layer. The retained
composition [image ports][writer-retain] admit initialization-only
recipes, not this frame edge; the static map routes and dual material
ownership cannot turn the cycle into a stock link. This is one checked
entry-point boundary, not evidence for a new general History API. No image is
fabricated, no live target is executed, and the study master,
shipping files and linked interval are unchanged.

    python references/farbrausch/studies/theta/visual/gen10/travel_writer.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k

### What changes the image

The checker does not use a generic chessboard. Its first stamp is centered
near (.2495,.249), while the next nine are centered at (.25,.25).
[RotateMul][rotate] mode 0, count 2, angle 1 uses a half turn and a full
turn (unit scales, center .5, clamp bits 3), accumulates both copies and
saturates. Four finite RGB controls in the editable source equations:
(300,256) stays white, (724,768) changes from black to white on adding
the half-turn motif, and (256,256) and (950,128) stay black. The normal
GPU lowering emits ten ordered glows in one pass, the seed, two copies,
store and ten mips. The isolated no-copy control emits identical brush
code but no copy stage. These are source/stock program checks, **not**
captured texels or a historic mip/filtering comparison.

### Deliberately missing: temporal ownership

In the pinned project, Select 1159 runs target writer 1158 first, then
the direct viewport. The writer changes the master viewport to
`rt.g10roehre` (1160, 512 × 512 A8R8G8B8). Its own panel 1164 (base
flags 0x300) sets TEX0 from that very target without a color fade. The
direct panel 1165 sets COLOR0 to 0xffc8c8c8 and multiplies by TEX0
from the same named target. Combining these into one generic texture or
moving both after the write loses the dependence. The viewport's color
and depth clear is not evidence that the texture sampled on the first
draw was zero. The [target switch][rt] uses the selected backend's
multisample view and optional copy; the archived executable's
build/options, initial sampled content and the actual resolve/read
behavior are not established. There is deliberately no neutral, held,
previous-scene or black image wired in its place. These recipes do not
extend the study master or qualify the shipping player.

To check against the licensed original, from the repository root:

    python references/farbrausch/studies/theta/visual/gen10/source_inputs.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k

Use `--write new.json` to rebuild an independent, editable copy; existing
files are never overwritten. The meshes, fixed-camera record, generated
texture stages and RPI1 encode/decode are checked by stock Nodewerk code.
The study inherits the original project's [attribution and CC BY-SA 3.0
terms][license]. No external photo, music, framebuffer or archived result
is included.

[project]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k
[rotate]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genbitmap.cpp#L1806-L1891
[rt]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L1620-L1647
[license]: ../../../../../../samples/theta/README.md#attribution-and-license-for-this-sample-and-its-packaged-content
[light]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/engine.cpp#L3931-L3971
[projection]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_start.cpp#L6761-L6793
[repeat]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genscene.cpp#L384-L409

[spline]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L1562-L1618
[ramp]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L1243-L1249
[travelpool]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.hpp#L18-L24
[travelblend]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genoverlay.cpp#L773-L810

[panelvm]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L1270-L1280
[panelvec]: https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_types.hpp#L920-L926
[meshbound]: ../../../../../../tools/nw06_static_retained.py

[cpu-ray]: ../../../../../../tools/nw13_render.py
[shader-ray]: ../../../../../../shaders/nw13/film.hlsl

[writer-link]: ../../../../../../tools/nw20_composition.py#L175-L205
[writer-retain]: ../../../../../../tools/nw06_retained_composition_v12.py#L143-L176
