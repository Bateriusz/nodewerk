# NW-43: Theta editable source study

This draft authors the first 352 source beats (153.043 s) on a single 48 kHz
clock. Open `theta.nwgraph` in Nodewerk Studio, with the twelve editable
Common scene graphs and JSON peers beside it. The soundtrack is an original
procedural timing-marker sequence, not a reconstruction of the music.

The saved `wormhole.nwgraph` supplies samples 333914 through 959999. It
generates two displaced 255-cell face-grid bands, bends and centers the
actual pair, draws 26 affine instances, then draws a separate flash grid.
Source material and camera timing use the same sampled clock. The output
adds the masked Theta layer before subtracting the FR layer, with RGB
saturation at each step. The masks use fresh editable rectangle shapes.
The wormhole continues through original event 39 (beats 38–46), after the
last title has faded at beat 40. At beat 46 the master resumes Generation 11
at its original local sample 960000, under the white hold. The opening
overlay and cross-cut flash timing are unchanged. The cross-cut rises over
beats 42–46, holds to 48 and falls to 52; its scalar white smoothstep is
not the original per-channel linear Screen ramp.

The height lookup uses periodic wide-truncated Q16 coordinates. The original
signed overflow result at large coordinates remains unknown. The source
mapping and other open reference-fidelity items are in `timeline.json`.

## Opening fade and flashes in Generations 5–8

The opening now rises from black. At beat 200, red reaches full intensity
first, then green and blue. The light recedes in the next shot. At beat
221, the entire runway brightens together and holds white for a beat.
The highway emerges through that same white and brightens again at beat 286.

The [final project](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k)
event ranges, raw record hashes and operator paths are in
`timeline.json` under `transition_source`. Each interval excludes its end.

| Beats | Event | Editable child | Effect |
| --- | --- | --- | --- |
| 0–8 | 43 | generation11 | Multiply by elapsed phase |
| 62–66 | 17, 18 | counterorbit → grid_cascade | Fade to black, then fade in |
| 78–82 | 16, 15 | grid_cascade → red_wells | Fade to black, then fade in |
| 110–114 | 72, 71 | red_wells → interlock | Fade to black, then fade in |
| 126–130 | 75, 74 | interlock → tripod_array | Fade to black, then fade in |
| 158–162 | 77, 76 | tripod_array → orbital_transit | Fade to black, then fade in |
| 200–208 | 11 | orbital_transit | Screen with three channel gains |
| 208–210 | 12 | long_runway | Release white |
| 221–223 | 14 | long_runway | Rise to white |
| 223–224 | 51 | long_runway | Hold white |
| 224–228 | 13 | highway_lattice | Release white |
| 286–288 | 28 | highway_lattice | Rise to white |
| 288–292, 296–300, 304–308, 312–316 | 27, 29–31 | generation5 | Release white |
| 318–320 | 38 | generation5 | Rise to white |
| 320–324 | 37 | generation9 | Release white |
| 351–352 | 79 | generation9 | Rise to white |

For film-production children, open `film` and edit `production.screen_layers`.
Counterorbit and Grid Cascade expose the same authored layer directly as
`render.screen_layers` on their retained renderer. Subtract
the child's start sample from each master boundary `ceil(beat*480000/23)`.
The opening uses one full-frame multiply. Its last key holds identity at
the later Generation 11 return. For Screen, multiply the display color
by `1-s`, then add `s`. Use the source phase for a rise, its complement
for a release, and one for the hold. Event 11 multiplies phase by the
event scale before byte saturation. The [byte store](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L1429-L1440)
writes X, Y, Z in low-to-high byte order. The packed color therefore
uses RGB gains of approximately 2.03, 1.62 and 1.41.

For each channel, author the linear endpoint `q = 8 + round(65280*s)`
in Q16 and use `65536-q` for its Screen multiplier. The eight-unit offset
is 1/32 of one output code and keeps complementary factors off byte
boundaries. Allow the layer to clamp **after** interpolation, or the
three colors will reach white together. The clock conversion and byte
rounding are approximations.

Each of the six middle children has one full-frame version-2 Subtract
layer. The outgoing store 529 uses the source `KV_TIME` phase. Incoming
store 524 uses its complement. The original byte store truncates `255 ×
phase`, so the authored Q16 endpoint is 65,280. The five outgoing ranges
end at their respective child cuts and the five incoming ranges start at
local tick zero. The same layer holds a zero offset in the intervening
ticks. Orbital Transit applies its existing Multiply and Add in order
before Subtract. The ten ranges cover 417,390 samples on the authored
48 kHz clock, with a measured error of at most one subtraction code
against the rational phase and separate binary32 phase models. The stock
title and display paths saturate RGB. The neutral control concerns
displayed RGB, while raw HDR intermediates can differ.

The old transit title and the runway's moving white card are removed.
The two earlier overlays, scene actors, camera paths, cuts, marker score
and endpoint stay in place. The seven events change the color treatment
only. Geometry, music, native playback and full-reference comparison
remain separate work.

## Generation 2: complete editable Counterorbit source

At beats `[48,64)`, `counterorbit.nwgraph` now uses the ordinary retained
renderer with all 141 geometry placements, five material roles, four
procedural images and eight authored point lights. It contains two lit static
groups with 40 and six placements, four opaque bodies, seven background
shells and four groups of 21 foreground shells. The box and sphere are
editable procedural prototypes generated during initialization. No finished
mesh, stored bitmap or original project container is embedded in the graph.

Open these nodes in Studio:

| Editable content | Nodes or parameters |
| --- | --- |
| Two static assemblies and their source motion | `mesh`, `mesh_aux`, `motion`, `motion_aux`, `common` |
| Subdivided body and sphere topology/UV controls | `body.recipe`, `shell.recipe` |
| Surface scale, rotation and motion | `surface_motion_0` through `surface_motion_4` |
| Shell count, extrusion, repeated rotation and batch scale | `render.instances` |
| Five material roles and eight point-light rows | `render.receiver_materials`, `render.lights` |
| Four procedural material images | `pattern`, `pattern_aux`, `sparkles0`, `sparkles1` |
| Camera, content aspect, grade and final subtract curve | `render.camera`, `content_aspect`, `grade`, `screen_layers` |

The child retains local samples `[0,333913)` and master samples
`[1001740,1335653)` on the 48 kHz score clock. For local tick `t`, its source
clock is `q = 2 + floor((5888t + 1370)/1875)`. The original repeating pulse
uses `p = fract(8q/1048576)`. Common echo, per-group motion, camera and the
new surface models share this exact rational clock. The subtract curve is
the existing authored version-2 layer: its local interval is
`[292174,333913)`, with Q16 endpoint 65,280. The two title layers and
cross-cut flash remain unchanged. Content aspect is 4:3 inside the FHD
output with viewport
`(240,0,1440,1080)`.

[`counterorbit.source.json`](counterorbit.source.json) binds the pinned
original records, the two-group reference, topology counts, source material
roles, repeated-matrix representation and complete authored inventory.
[`timeline.json`](timeline.json) retains the original event, clock and open
reference-fidelity boundaries. To regenerate this same ordinary graph and
its receipt from an independently obtained pinned original project:

```sh
python tools/ci/theta_ordered_surfaces_source.py --project /private/theta_final.k --out /tmp/counterorbit.nwgraph
```

The supplied graph is 55,780 bytes with SHA-256
`18c9109b947e719fa214a68fc94f0e7ca20179ced9d9803fd0570ae98ebbfc74`.
The ordinary compiler and master export use it directly; the helper is an
optional source comparison and is not part of playback or mandatory demo CI.
The generic source/wire contract and neutral example are documented in
[Editable retained ordered surfaces](../../docs/retained-ordered-surfaces.md).
Direct FHD/QHD and linked FHD/QHD/UHD use the ordinary package routes. A direct
UHD child exceeds the existing 64 MiB output-buffer bound; the linked master
is the supported UHD route.

The Common adapter uses an explicit opaque, additive-pass-0, additive-pass-1
order. The original pass-0 ties depend on an allocator-derived key, and its
frustum/importance light culling is distinct from the fixed eight authored
contributions here. The repeated source matrices have a documented residual
when represented by compact Euler controls. Shader arithmetic, initialized
geometry, fixed stable depth samples, complete complementary order images,
source edits, title/subtract joins and ordinary exports have distinct evidence
scopes in [PR 242](https://github.com/Bateriusz/nodewerk/pull/242).
These do not establish original-player pixel identity, physical GPU behavior,
the original soundtrack or completion of the later unbuilt film.

The earlier six-box proxy and subtract-only native receipts remain bound to
their historical source revisions. Their preserved helpers and pixel oracles
must not be applied to this different complete graph or relabeled as its
qualification. The complete-source observation sources and receiver commands
are retained at the exact qualification revisions linked from PR 242; future
requalification uses the existing explicit focused route with reviewed
current-source proofs.

## Grid Cascade foreground, sky and spatial post

At beats `[64,80)`, `grid_cascade.nwgraph` contains the source-derived
foreground, moving camera and model curves, three shadowed point lights,
and the subdivided inward sky shell with its seeded star texture. The
foreground retains its 25 weighted placements and six model owners. The
ordinary retained renderer keeps the original 1024×512 source storage and
fits the 2:1 content into the saved FHD output.

The sky uses three ordered subdivision passes over the original six UV
charts, separate source First groups and physical aliases, face-normal
accumulation, inverted winding, and the ordered position scales 256 then 33.
Its editable 1024² Dots recipe uses density 3 and seed 0, with ordered
last-writer collision behavior and the complete mip chain. Initialization
generates the geometry and texture from these recipes.

Open these nodes in Studio:

| Editable content | Nodes or parameters |
| --- | --- |
| Displaced grids, box and bent white strip | `displaced_grid.recipe`, `box_1485.recipe`, `white_strip_bend.recipe` |
| Foreground model curves | `rotated_0` through `rotated_2`, `pseudoramp_0`, `pseudoramp_1` |
| Common scene translation | `source_scene_offset.transforms` |
| Foreground material images | `grid_image.recipe`, `white_flat_equivalent.recipe` |
| Subdivided inward shell and ordered seeded stars | `sky_shell.recipe`, `sky_dots.recipe` |
| Camera curves, source window, lights and material roles | `render.camera`, `render.lights`, `render.surface_program` |
| Incoming and outgoing subtractive fades | `render.screen_layers` |

The existing master selects local samples `[0,333913)` at master samples
`[1335653,1669566)`. At local tick `t`, the source clock is
`q = 2 + floor((5888t + 1114)/1875)`. Camera and model scalar curves use that
same clock. The incoming `[64,66)` and outgoing `[78,80)` subtractive fades
are unchanged. The first eleven cue clocks and both title intervals remain intact.

The editable v15 `spatial_post` follows Select512's direct and filtered
routes in the pinned original. Color513 uses RGB tint 96 and MUL4 gain 64.
Blur519 uses the source radius and amplification words `410e6666` and
`40800000` and a four-stage limit. The resulting diamond passes use weights
64, 64, 64 and 255. Merge523 smooths the preserved direct branch and the
filtered branch with gain 64. Its active output feeds the existing aperture,
grade and screen fade. The selected 1024×512 working extent adds two RGBA8
planes and a canonical RSP1 axis bank. `timeline.json` records the graph and
its original Event 53/1530 provenance under `grid_cascade_source`.
[Stage C design](https://github.com/Bateriusz/nodewerk/issues/112#issuecomment-7720574789)

[PR 265](https://github.com/Bateriusz/nodewerk/pull/265) and the
[Stage A adoption note](https://github.com/Bateriusz/nodewerk/issues/112#issuecomment-7706883002)
retain the earlier foreground qualification. [PR 272](https://github.com/Bateriusz/nodewerk/pull/272)
tracks Stage B source/package qualification and the scoped Windows WARP
shell/Dots observations. The successful [native attempt](https://github.com/Bateriusz/nodewerk/actions/runs/49421266697)
checks initialized mesh/texture bytes and frozen compact pixel, depth,
culling and lifetime controls. The preserved failed attempts and their
diagnosed repairs remain part of the Stage B record.

The [Stage C WARP observation](https://github.com/Bateriusz/nodewerk/pull/280#issuecomment-7724059682)
compares the ordinary non-release FHD v14 and v15 packages at local tick 166956
(master sample 1502609). The complete 1024×512 Scene textures match byte for
byte. The v15 Merge texture and both 1920×1080 presented outputs match the
frozen reference for this observation. Whole-cue rendered fidelity,
continuous playback, original-player pixel identity, soundtrack/audio and
physical GPU acceptance remain open. [Issue 112](https://github.com/Bateriusz/nodewerk/issues/112)
tracks the remaining Theta reconstruction.

## Attribution and license for this sample and its packaged content

**Original: fr-038: theta**, final version 1.01, Farbrausch, released at
the Ultimate Meeting 2004. paniq: concept, music, graphics, design and
direction; cp: additional graphics and design; ryg: main code and additional
tweaking; chaos: code; fiver2 and gizmo: werkkzeug3 co-development.
The [original credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/readme.txt)
also credit kb and yoda for namedropping.

The upstream [project files and music](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta)
carry this [license notice](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/LICENSE):
[Creative Commons Attribution–ShareAlike 3.0 Unported](https://creativecommons.org/licenses/by-sa/3.0/).
The source-derived Theta graphs and reconstructed audiovisual content, including
that content in a generated package or player, are adaptations distributed
under the same license. Keep this attribution, identify downstream changes,
and distribute adaptations under the applicable ShareAlike terms. The
authors of the original have not endorsed this reconstruction.

Nodewerk reconstructs a partial timeline with editable procedural operators,
including replacement masks, substitute scene materials, and a new timing
score rather than the original soundtrack. No original recording, photograph,
font or stored mask is included. The independently developed Nodewerk engine,
Studio, compiler and player **software** retain [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0);
that software license does not relicense the adapted demo content. The
sample README is included with the editable sources in the standard package.

## Build the authored graph

From the repository root with the documented pinned Nodewerk toolchain:

```sh
python tools/nodewerkc.py validate samples/theta/theta.nwgraph
python tools/nodewerkc.py compile-package samples/theta/theta.nwgraph theta.nwp --dxc "$DXC"
```

With the normal Windows release build toolchain, the same source can be
submitted to the ordinary standalone export command:

```powershell
python tools/nodewerkc.py export samples/theta/theta.nwgraph theta.exe --dxc (Get-Command dxc.exe -ErrorAction Stop).Source
```

## Editable film CI delivery

This draft opts into the existing [version 2 editable film delivery contract](../../docs/ci/editable-release-samples.md)
with [`delivery.json`](delivery.json). It declares the exact master, twelve
child graphs, one master title asset, local procedural marker score, manual tools
and nonruntime timeline evidence. The score SHA-256 is the compiled NWAS
digest, not the JSON file hash. Update the manifest and master score digest
alongside any score or peer change; the connected visual end must equal the
score duration with no silent coda.

Ordinary pull request integration qualifies the reusable engine. Use the
explicit qualification revisions linked above for the Counterorbit readbacks.
Production Demos builds the integrated editable source and independently reopens the FHD,
QHD and UHD artifacts. Original-release comparison and physical RTX playback
remain separate acceptance steps.

## Repeatable source-clock checks

Run the sample-owned manual witness from the repository root:

```sh
python -B samples/theta/verify_source.py --negative-controls
```

It uses the ordinary Nodewerk parser/composer, including actual procedural
score compilation, and compares its admitted clip order, exact half-open beat
windows, title order and placement intervals, score hash and observed source
peers against the independent authoring ledger. The report separates the
authored prefix from the full reference timeline. Negative controls mutate
in-memory admitted records (one-tick clip/title drift, stale score identity,
missing peer, reordered clips, the old beat-40 cut and a reset return clock); they check the witness, not the compiler.
They do not change the saved graphs or authoring ledger.

On Windows the optional sample helper runs the same check, then invokes the
ordinary standalone export. Use an output path outside the source project:

```powershell
powershell -NoProfile -File samples/theta/build.ps1 -Output C:\Temp\theta-study.exe
```

For relocated editable sources, pass `--nodewerk-root` to the Python witness
or `-NodewerkRoot` to the PowerShell helper, pointing at a compatible checkout.
Use the normal pinned toolchain; the helper does not install or substitute
tools. These are sample-owned manual authoring helpers, not CI entry points
or new required checks. They do not replace the manifest or independent ZIP verification,
and do not qualify native playback, hardware performance, or original
reference fidelity.

## Source and coverage

[Issue #112](https://github.com/Bateriusz/nodewerk/issues/112) and
[`timeline.json`](timeline.json) record the source graph identity and portions
authored, approximated and still absent. The camera, presentation and audio
share the source beat mapping; ordinary authored substitutes do not claim
reference pixel, engine-semantic or soundtrack fidelity. Neither source music
nor the photograph, original fonts, meshes, code, captures, compiled NWP or
executables are included. The generation8 roads, two independent moving streams, and camera are an
authored stock scene. Its separate photographic landmark is intentionally
unfilled. The alternative landmark and faithful source particles remain
outside this study. A wider rights/visual
decision, original title glyph fidelity, remaining scene-material differences,
later retained surfaces and the unbuilt beats all stay open.


## Interlock [112,128)

The [Event 54 source inventory](https://github.com/Bateriusz/nodewerk/issues/112#issuecomment-7726025331)
for the same licensed final project supplies the gate placement and camera
anchors in `interlock.nwgraph`. In Studio, open the film scene and inspect
`cp2b_0` through `cp2b_9` and `cp2c_0` through `cp2c_9`. Each has six
tiled faces. Events 55–70 alternate the two branches every beat. The step
keys sit on the final sample of each outgoing beat because a step holds
its old value through that key. The inactive group stays behind the camera.

The shared `gate_hinge` moves the core by (0, 0.5, −0.5) before X rotation
as in 1560/1561. Its face children use the same local offset. The hinge
positions combine 1572/1573 (Y −0.5 and Z word `beffffff`) with 1579/1580
(Y −1 and Z −1 or −2). Multiply 1610 adds (0, 0.005, −2) per copy in the
parent frame. This preserves the local pivot and placement pattern.

The same 20 editable gate owners now use the reached X-rotation stores in
mesh transforms 1565 and 1566 rather than the eased study angles. Events
55–70 each supply a one-beat phase `p`. The connected animation adds 1 to
`p`, applies the fractional RAMP, divides by −4 and adds 0.25 turns before
storing X. The disconnected `cp2rot` spline node does not feed those stores.
On each existing active beat the first and last playable ticks use the
source integer-phase angles. The stock linear track interpolates between
those two values and resets at the next beat. This preserves the swing and
reset, not the original per-tick phase quantization; outside the half-open
cue the terminal key holds the last sampled angle.

The contrasting tiles, rails and lighting remain substitutes. Source
`cp2jump`, common `echo2`, the other geometry, original materials, particles
and post chain remain open.

Viewport 1622 drives the camera. Local sample `t` uses the phase
`min(1, (2 + floor((5888 × t + 346) / 1875)) / 1048576)`.
At each quarter-beat boundary the editable position and target sample
`cp2.trans` and the forward axis of `cp2.cam.rot`. X is reflected to map
the source camera to the film renderer's right-vector convention. The
last key at 333913 sets the interpolation endpoint. The shot uses near
0.125 and a 90° vertical field of view. Linear tracks between anchors,
fixed world up, the 16:9 frame and the study's finite far plane differ
from continuous source rotation, roll and projection. The master placement,
both subtract fades and the marker score are unchanged.

## Tripod Array [128,160)

`tripod_array.nwgraph` owns the tetra, torus and central cylinder, jumping
Grid boxes, fixed stars, black shell, gray circles and Sparkles as seven
editable geometry and material paths. It generates six image pyramids from
typed source controls. The gray circles and Sparkles each keep their own
depth-tested additive draw after the opaque and lit passes. Tetra specular
accumulates in the pre-post alpha channel.

The frame pose bank evaluates the original cp3 camera curves and the repeated
cp2jump offset on the local cue clock. It also owns the tetra, eleven gray
circle placements and the two five-box Grid groups. The Grid groups share
one seed and retain their distinct outer transforms and phase offsets. The
ordinary Color, Blur and Merge chain feeds the existing aperture and subtractive
fades. The master retains its neighboring cues and substitute score.

The source uses Nodewerk's bounded binary32 geometry and sampling, fixed
aperture, and cube-depth point shadows. The original renderer's stencil shadow,
driver rounding and allocation order differ. The editable source makes no
claim of pixel identity with the original demo.

## Generation 5 lattice [288,320)

The twelfth clip, `generation5.nwgraph`, follows Highway lattice at
master tick 6,010,435 and ends at 6,678,261. Five procedural marker tones
follow the flash onsets. The original music and Gen9RT passes remain open.

Event 5 drives 727 through Select 725 and viewport 723. Cube 705, scale
706, Multiply 711/712/714 and Center 715 give a centered 16 × 16 × 16
lattice. One film unit represents 16 source units. The eight-unit edge
becomes a half extent of 0.25. Translate the even repeat by 0.5 on each
axis so centers lie between −7.5 and +7.5.

The camera samples cubic `campos5` and the forward axis of `camrot5`
at quarter beats, with adjacent samples at position wraps. Wrap each
coordinate into [−8,8) in source units before reflecting X and scaling.
Linear interpolation, fixed world up, normalized shot phase, finite far
plane and the 16:9 canvas approximate the original projection and motion.

The two Screen layers use the preceding highway's multiply/add convention.
Subtract 6,010,435 from each absolute ceil(beat × 480000/23) boundary.
Events 27, 29, 30 and 31 release white for four beats starting at
288, 296, 304 and 312. Event 38 rises to white over the last two beats.

A silver material and two authored lights expose the moving lattice.
The inner material selection, animated scene offset, fog and live image
content remain open. In particular this graph does not implement event 50
(reverse half phase), the two Gen9RT targets feeding materials 731/732,
or the original score. The current frame-color bank supports authoring
only. The master includes the 32-beat consumer study without claiming
live render-target sampling or visual parity.

## Generation 9 city [320,352)

Clip 13 connects event 36 (operator 981) to the master at sample
6,678,261. Its 667,826 samples end at 7,346,087 on the same 48 kHz clock.
The [standalone study](../../references/farbrausch/studies/theta/generation9/generation9.md)
documents the four perimeter boxes and the two 129-key tracks retained
here. Its coverage statement describes the earlier, unlinked version.
The direct path is Add 977 → Transform 978 → viewport 980 → 981.
In the credited final project, event bytes [242440,242552) hash to
`e4a782ba4d82063378bcbb55830366574446890a1453d11c63dc01e462ee836d`
with SHA-256.

On page 15, load 119092 reads `mesh.citycomp` (Add 134296, Store 134440).
Multiply at bytes 119640 and 120424 makes three copies along each of
−64 X and +80 Z. Center at 121784 centers X/Z and floors Y. The ground
cube at 133196 starts at −1, so the component rises one source unit.
Reflect X and divide dimensions and positions by 16. Each of eleven
editable box shapes repeats with counts (3,1,3) and spacing (4,1,5).

The following centers include the floor lift, before reflection and scaling.
Multiply 133672 also turns the eight rows from `mesh.cityblock` by half
a turn around Y, negating both horizontal coordinates for the second copy.

| Cube byte | Size | Center |
| --- | --- | --- |
| 126860 | 8 × 16 × 40 | (24,10,0) |
| 127268 | 40 × 16 × 8 | (0,10,32) |
| 126256 via 127896 | 12 × 1 × 44 | (24,1.5,0) |
| 126364 via 128088 | 44 × 1 × 12 | (0,1.5,32) |
| 127160 | 1 × 1 × 8 | (7.5,8.5,8) |
| 127052 | 8 × 1 × 1 | (−16,5.5,13.5) |
| 125820 via 127992 | 24 × 1 × 1 | (−8,11.5,−18.5) |
| 125712 via 127992 | 1 × 2 × 1 | (4.5,11,−18.5) |

The inner group at 132432 pairs a 12 × 1 × 12 plinth (129792, scaled
at 130680) with an 8-unit cube (131284). The plinth assumes unchanged
axes at 131216. Multiply 132712 and 133072 followed by Center 133884
place six pairs at X ±8 and Z −16, 0, 16, with centers at Y 1.5 and 6.
Each tile thus contains 29 boxes including the floor, for 261 repeated
instances plus four walls. The city is static. Two linear Screen layers
release white over beats 320–324 and restore it over 351–352. Two marker
tones identify their onsets.

The silver material and lights still substitute for the original surfaces,
including BWCityRectFB, BWRectHFB and Black. Bent bridges, tower, pipes,
particles, camera modulation, roll and projection matching remain open.
This direct view supplies neither the reverse-phase viewport 979 nor the
256 and 128 square targets needed at beats 288–320. No original audio,
visual parity, package playback or RTX qualification is claimed.
