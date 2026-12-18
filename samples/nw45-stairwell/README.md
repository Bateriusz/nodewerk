# NW-45 · The stairwell and Endlight chamber

A 62-second, thirteen-window production candidate. It follows selected
`s.end.stairs01` architecture from the `sc.en01` threshold through
`sc.es07`, then looks into the connected `wood.01` environment and
Endlight chamber. It is not a level or a recreation of the interactive game.
Open `nw45-stairwell.nwgraph` in Nodewerk Studio built from the same revision
as this sample, with the version 3 rounded rectangle material field. Keep
its five linked editable scenes and `passage.song.json` beside it.
There are no imported visual or audio assets.

| Presentation ticks (48 kHz) | Authored camera window | Child |
|---|---|---|
| 0–192000 | Approach from the sc.en01 side of 17164 | passage.nwgraph |
| 192000–432000 | Two rising sc.es01 modules | passage.nwgraph |
| 432000–576000 | 17160 / sc.es02 landing | passage.nwgraph |
| 576000–816000 | Turn from sc.es02 toward the half-pipe based timber roof | vault.nwgraph |
| 816000–1056000 | Cross 17155 into sc.es03; approach 17151 | vault.nwgraph |
| 1056000–1344000 | Cross 17151 into sc.es04 | high-stair.nwgraph |
| 1344000–1632000 | Cross 17145 and look back into warm sc.es05 | high-stair.nwgraph |
| 1632000–1840000 | Turn back and cross 17138 from sc.es05 into sc.es06 | end-gallery.nwgraph |
| 1840000–2048000 | The last bowed stair flight in sc.es06 | end-gallery.nwgraph |
| 2048000–2256000 | Cross translated 17133 and reveal the wider sc.es07 roof | end-gallery.nwgraph |
| 2256000–2484000 | Pass beneath the shared timber, then rise through the side opening | wood-side.nwgraph |
| 2484000–2708000 | Pass the fixed frame of the separate sc.en03i placement | wood-side.nwgraph |
| 2708000–2976000 | Circle the Endlight chamber's basin and stationary grate | wood-side.nwgraph |

The first seven windows retain the timing of the
[34-second author checkpoint](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7465820588).
At the `sc.es02` landing, the third shot now uses the incoming fourth
shot's 56° vertical field of view instead of 53°. The same north pier
and lamp appear in both children. After the camera rebase `(x+32,y−10,z)`
at tick 576000, their framing no longer jumps in scale due to the lens.
This is an authored match cut, not an original GameCam setting or a claim
of identical shading or visibility on the two sides of the cut.

The fourth child starts at the same camera point and direction after rebase
`(x+32,y−10,z)` from the third child's coordinates. Camera paths, lens,
cut timing and the final look up are the new cinematic choreography, not
source motion reproduction. This is a match of written poses across the
cut, not proof of equal adjacent render frames. New original score events
for the R4 child start at 1632000. Those and all earlier events are
unchanged; the final coda score starts at 2256000 and ends at 2976000.
The last three windows begin by transforming the end-gallery terminal
eye, target and forward vector into the assembled sibling frame. The
gallery-to-side cut remains at 2256000. The incoming point sits below the
source 14790 visibility bounds. The side child carries the gallery's terminal
timber and two masonry slabs through the same coordinate chart. Its first
camera travels beneath that structure, rises near the opening and rejoins the
existing exit pose. Four nearby authored step and edge positions follow the
revised path. The original viewport follows the player's GameCam. The camera
rail, hard cut and pose match belong to this film. Original collision,
continuous source visibility and interactive motion remain open.

The score is compiled from editable procedural note/instrument controls,
not a reconstruction of the original music or use of source recordings.

See [source coverage and material limits](SOURCE-MAP.md) for what is actually
mapped and where native/reference evidence is still required.

## Adjacent stair timber

The first two gallery shots now travel through all 96 timber members of
the source `sc.es06` assembly. The editable graph uses 144 finite stock
solid cells: 72 single bodies and three cells for each of 24 tapered
profiles. The source treads replace the earlier 23 staging treads and
their 23 edge strips. The gallery contains 605 objects and six lights after
the architectural and lamp adoptions below.

The shared camera boundary at local tick `416000` moves down with its
target to pass beneath the source crosspiece. Other keys and the
gallery-to-side cut remain in place. The source shadow flags distinguish
the upper casting members from the noncasting assembly; the existing
analytic timber surface is still an interpretation of the original
material. See the [complete es06 timber mapping](SOURCE-MAP.md#adjacent-es06-timber)
for the source lattice, finite cells and remaining appearance work.

## Adjacent stair architecture

The gallery also carries all 15 remaining architectural owners of `sc.es06`:
roof plates and posts, the halfpipe, masonry, circular fixtures and their
octagonal caps. Their 136 editable stock cells replace 14 staging objects.
The original longitudinal stations and finite openings remain; the caps use
the source's eight-sided boundary. The camera, six lights, three gallery
windows, peer scenes and score are unchanged by this addition.

Together with the timber, this increment represents 111 of the root's 175 source
owners; the lamp adoption below supplies the remaining 64. The original bitmap,
bump and material-pass appearance remain separate work. The architectural bodies
use the existing wood, brick and porcelain surface fields. All are source
noncasters, while retaining their ordinary primary and applicable secondary
ray participation. See the [architecture mapping](SOURCE-MAP.md#adjacent-es06-architecture)
for the finite source geometry, material assignments and measured budgets.

## Adjacent stair lamps

The gallery now contains all 64 source lamp owners from `sc.es06`, completing
the geometry mapping of its 175 drawable owners at the documented numeric
boundary. Their 24 shared finite exterior prototypes store 368 original
triangles and instantiate 896 triangles. Every nonplanar quad retains the
source's first-corner diagonal. Each lamp has one ordinary object, material
and caster identity; no internal cell caps or extra surface thickness are
introduced.

The source's 16 casting and 48 noncasting owners keep that distinction through
the existing point-shadow policy. All remain primary-visible. Timber and
vault-wood bodies use the existing stationary color/bump fields; porcelain,
the ordinary brick postlight material, bloom and Reinhard chain remain in
place. Nine earlier es06 housing/core/grille placeholders retire while the
es07 fixtures, camera route, lights, peer scenes and score stay unchanged.

The gallery explicitly allows 8,388,608 pixel-work units through its existing
local resource setting. Host proof memory, geometry work, source size and
player resource limits retain their prior bounds. See the [lamp source map](SOURCE-MAP.md#adjacent-es06-lamps)
for source masks, finite-edge semantics and qualification scope. This geometry
coverage does not claim original bitmap appearance, historical stencil pixels,
GameCam motion or complete demo reproduction.

## Inspect the terminal vault

The gallery contains 34 editable stock solid cells for the terminal vault,
profile plates and two posts. Its authored motion still passes beneath the
existing timber. The separate inspection pose looks above that foreground
and shows the vault's planar chord and the two plate profiles with the full
room in view. See the [terminal vault source mapping](SOURCE-MAP.md#terminal-vault-in-the-gallery).

Open `end-gallery.nwgraph` in Studio and use Save As to create a local
inspection copy. In the `film` node's `scene` parameter, find
`cameras[0].shots[2]` (`the_terminal_gallery`). Remove `position_track`
and `target_track` from that shot and enter these static values. Save and
reopen the copy, then scrub to local tick `540000`.

| Field | Inspection value |
|---|---|
| `position` | `[-21.5, 10.5, -3.5]` |
| `target` | `[-26.5, 16, -0.5]` |
| `up`, vertical FOV, aspect | `[0, 1, 0]`, 61°, 16:9 |
| Near and far | 0.07 and 39 |

Use the linked master for the authored rail, the original 13 windows and
the score. The inspection copy is an editable local view of the same
gallery and has no master link.

## Ordinary Windows follow-on

Use a pinned [Windows SDK developer shell](https://github.com/Bateriusz/nodewerk/blob/c496d506a5c781a56355662e2b206c731ba213c0/docs/whole-film-export.md).
Set both path values:
```powershell
.\build.ps1 -SdkRoot C:\src\nodewerk -OutputDirectory C:\out\nw45-test
```
The wrapper validates the editable master, exports one FHD Common EXE,
checks the exact asset and controlled sample-clock transport markers for
thirteen cues and both endpoints at 2976000, including the SHA-256 of the
exported `film.nwp` and the NWAS score digest declared in the master. Both
native observations must identify those same bytes, and the EXE/package
hashes must remain unchanged during the checks. The wrapper then reports
the EXE SHA-256. These commands
prepare native evidence, not proof of visual quality, audible sync or
authoritative playback timing on RTX. The wrapper was not run on Windows
for the previous author checkpoint.

## Editable release delivery (v2)

The canonical `samples/nw45-stairwell/` project now opts into the
[editable sample-local score contract](https://github.com/Bateriusz/nodewerk/blob/fb9e8f07c4e299de45bf0259bc9eddcce632d3fc/docs/ci/editable-release-samples.md)
introduced by PR #126. Use a Nodewerk SDK containing that qualified
baseline for delivery. `delivery.json` declares the existing five linked
children, exact local `passage.song.json` score, and the same NWAS SHA-256
as the master. The score and connected clip lane both end at 2976000 ticks
(62 seconds, 48 kHz), without a silent presentation coda.

Main Production exports the shipping FHD/QHD/UHD artifacts with their
editable source peers. Explicit sample delivery can also produce a named
`nw45-stairwell-fhd.zip`. Independent artifact verification checks the
native package, source identity and shader/score contracts. Ordinary PR
integration runs neutral engine witnesses; authored gallery captures and
reference comparisons run through explicit reproduction validation.
Real RTX playback and reference still/motion acceptance remain separate.

R8 corrects the local color/bump projection of three transverse brick
walls and eighteen timber braces using the existing stock material
contract. The R7 playback succeeded but the appearance was not accepted;
this projection repair does not recreate the original procedural bitmap
layers. See [R8 evidence and remaining material work](SOURCE-MAP.md#r8-material-projection-repair--stock-route-not-fidelity-approval).

## Terminal masonry and north-wall course

`end-gallery.nwgraph` uses one editable box for both terminal masonry slabs.
The [source mapping](SOURCE-MAP.md#terminal-masonry-envelope) records their
shared dimensions, mirrored placement and nominal inward planes. The north
slab keeps its registered six-cell course with axes −0.375 along local X
and Y and phase (0.09375, 0) at its new center. Earlier course and room
observations refer to their original geometry and source identities.
The terminal gallery now includes the complete 36-piece timber assembly
from the selected source branch. It retains the four earlier supports and
adds 32 editable companions. All fourteen below-slab probe rays now have a
timber surface in the authored CPU scene. Four of the earlier supports
remain the first owner at their probe sites, and four have a closer timber
companion. The [source mapping](SOURCE-MAP.md#terminal-timber-supports)
records the full-room comparisons, remaining drawable families and
historical appearance work.

## Lower terminal timber and preview handoff

The gallery also includes all 36 drawable members of lower source body
16996, across both placements. They use editable stock geometry and the
analytic timber material. Their source disables volume shadows, represented
by the existing point-shadow exclusion. The authored eye and target move
together at two gallery controls and at the first side control to clear
the lower body. The last displayed gallery tick and the terminal key are
distinct samples. See the [lower-body source and camera mapping](SOURCE-MAP.md#lower-terminal-timber-and-preview-handoff)
for the exact controls and scope.

## Upper and tapered terminal timber

The gallery also includes the 12 upper and 12 tapered timber members in
both source placements. The upper members reuse the support, upright and
shear profiles. Finite stock box intersections form six editable tapered
profiles. The upper members cast point shadows and the tapered members
use the source's caster exclusion. The gallery extends to Y 25.3125 to
contain the taller profiles. The existing camera route clears both groups.
See the [source geometry and caster mapping](SOURCE-MAP.md#upper-and-tapered-terminal-timber).

## R11 source-shaped north-wall bricks

R11 introduced the rounded rectangle array on
`north_terminal_masonry`. The [R10/R11 four-view comparison](evidence/north-wall-cpu-r11.png)
shows narrower joints and rectangular brick faces in near/grazing views of
the complete room. At the same 160x90 raster, the far and authored views
under-resolve thin mortar: horizontal joints disappear and vertical joints
become dotted. This does not qualify distant filtering or moving stability.
The surface remains flat and clean: original
wear, bitmap colors, filtering, relief and full source appearance remain open.
The owner's rejection of the complete cinematic has not been resolved.

This is the [approved R2 increment](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7583517003).
The R11 course exposed the decoded source's separate flat extent
and edge width, with two horizontal copies and three ordered rows. Ground
becomes RGB (0.25, 0.25, 0.25). R10's prelight endpoints, zero bump, course
endpoints, unit wash and coordinates remain. All 200 objects, six lamps,
ordinary material properties, seven other brick receivers, original camera
tracks, clocks, bloom/tone, other children, thirteen master cues and score
are unchanged.

The [R11 receipt](evidence/north-wall-cpu-r11.json) binds its historical source,
Studio Save/Reopen, exact scene and peer controls, four unchanged depth arrays,
actual compiler bounds and Linux diagnostic export. These are CPU stills at
160x90, enlarged 2x. Shipping remains Full HD. See the
[source mapping and numeric scope](SOURCE-MAP.md#r11-source-shaped-rounded-rectangle-array).

The historical hosted Common proof covers three 160×90 first captures. It checks all
144 frozen RGB samples from sixteen arithmetic swatches, followed by two
ordinary ray captures of the actual north-wall box at source tick 540000.
Those observers retain the actual near camera, material, six lights and
effects and remove the other 199 objects. Each arm checks all 14,400 pixels
for finite RGB and opaque alpha. The two wall arms each check eight fixed
source-derived RGB values at absolute error at most 0.005 per channel. The
first wall capture must reject the after-edit values at all four joint
positions when substituted as a stale v2 result. The same stock release
reader and adapter must complete and retire all three sessions. The frozen
values and the scoped adoption are recorded separately.
[Reviewed comparator](../../fixtures/nw13/nw45-isolated-wall-roi.json) ·
[Scoped adoption](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7587813516)

The earlier full-room hosted observation passed the swatches and failed the
before-edit room with device removal. The after-edit room stayed pending.
The one-shot InfoQueue follow-up reproduced removal after queue submission
before the fence signal and later exited with an access violation
(`0xC0000005`). The cause is unresolved. The isolated witness has one box
and a different occlusion context. Its frozen pixels exercise lighting and
tone mapping, while its bloom threshold is unreached there. Full-room
physical comparison, playback, presentation, performance and owner visual
acceptance remain open. The unchanged product continues through the
ordinary full-HD export and independent artifact verification lanes.
[Original observation](https://github.com/Bateriusz/nodewerk/actions/runs/48545624736) ·
[InfoQueue follow-up](https://github.com/Bateriusz/nodewerk/actions/runs/48550532893)

## R10 north-wall course candidate

R10 used one intermediate existing-parameter recipe on
`north_terminal_masonry`. The [R9/R10 image comparison](evidence/north-wall-cpu-r10.png)
shows the actual room at near, far and grazing views plus a frame from its
unchanged authored camera. R10 produces readable staggered blocks in these
views. The joints remain broad and rounded, without source dirt or relief;
this candidate is still subject to the owner's open visual rejection.

Only `brick_terminal_north` changes. Its prelight endpoints become the
constant RGB (0.3, 0.1865, 0.1255), bump height becomes zero, and ground and
wash become unit RGB. Course low is RGB (0.12, 0.12, 0.12), high is unit RGB,
and the existing axes, phases and half-row stagger remain. These deliberate
neutralizations remove the earlier unrelated soft spots and broad bump
while the selected course shape is evaluated. The other seven brick
receivers retain their original material response. No geometry, lamps,
ordinary material properties, camera tracks, clocks, bloom/tone, other
children, master or score changes.

The [exact R10 receipt](evidence/north-wall-cpu-r10.json) records that revision's
source hash, ordinary Studio Save/Reopen, source/ray controls and rendering
method. All four before/after depth arrays are identical. These are CPU
stills at 160x90, enlarged 2x; shipping remains FHD. Current native stills,
moving stability, source-aligned comparison and owner acceptance remain
open. The older R9 motion and export evidence applies only to its recorded
source, not to the current R10 candidate. See the
[source shape and remaining work](SOURCE-MAP.md#r10-single-intermediate-course-trial).

## R9 north-wall material checkpoint

R9 introduced the qualified v2 postlight option for
`north_terminal_masonry` alone. Its `brick_terminal_north` material cloned
the existing brick color, bump and ordinary material values, then added
independent staggered course and wash factors after lighting. The seven
other brick receivers keep their original binding. The complete room still
has 200 objects and six lights; its geometry, cameras, clocks, bloom and
the other four children are unchanged.

This is the first actual product application of [#140](https://github.com/Bateriusz/nodewerk/pull/140),
following the [accepted north-wall plan](https://github.com/Bateriusz/nodewerk/issues/133#issuecomment-7482413702).
The source was edited, saved and reopened through the ordinary Studio model.
Studio writes the existing default Common export settings explicitly.
Use the ordinary master and export wrapper above; no special runtime is
required. See the [recipe and remaining visual work](SOURCE-MAP.md#r9-north-wall-product-slice).

The [near/far/grazing comparison](evidence/north-wall-cpu-r9.png) and
[eight-sample authored-camera traverse](evidence/gallery-traverse-cpu-r9.gif)
show actual Nodewerk CPU output from the complete room, with the original
lamps, bloom and tone chain. The left panels retain the clone and existing
prelight/bump while disabling only postlight; the right panels use R9.
The stills use diagnostic cameras at 160x90, and the traverse uses the
unchanged authored camera at 96x54. Nearest-neighbor enlargement and sparse
motion sampling are explicitly labeled. The shipping graph remains FHD.
The [receipt](evidence/north-wall-cpu-r9.json) binds these results to the
published source tree and records the source, ray, depth and export controls.

The field is visibly active, but the result is soft periodic spots rather
than convincing brick courses, mortar and surface wear. The authored
traverse also gives the selected wall little screen area. This is a
failed visual comparison to guide the next correction, not fidelity
progress inferred from an RGB difference. The prior owner visual rejection
remains open; do not extend this recipe to other children as accepted
reconstruction. The CPU images and Linux diagnostic export establish no
native image parity, real-time playback or physical RTX performance.

## Roof point-shadow participation

The gallery now declares `point_shadow_casters` version 1 with the single
exclusion `outer_es07_shell`. This maps the source roof's
`ShadowEnable(false)` branch while keeping the roof visible to primary rays.
The separate rib and other objects continue casting. The change does not
move a light, delete geometry or alter material recipes, cameras, cues or
score. See the [reusable film contract](../../docs/nw13-procedural-film.md#point-light-shadow-participation)
and [implementation PR](https://github.com/Bateriusz/nodewerk/pull/224).

Historical material/camera observations authenticate the complete current
source, reverse the caster declaration and restore the earlier course axes
and phase. Live shadow comparisons keep the current course in both arms
and change only the caster setting. The offline FHD qualification uses the exact Windows focused
selector below. It exports the ordinary finished PE and verifies the actual
selected programs and both resealed Windows donor PEs independently.

`tests/test_ci_nw45_point_shadow_native.py::test_nw45_offline_fhd_and_donors_windows`

Receive the downloaded `evidence/nw45-point-shadow-fhd` directory with its
`focused-receipt.json` using `tools/ci/nw45_point_shadow_native.py --offline-fhd`
and the exact run, attempt, repository and base options. Supply the expected
PR independently with `--pr` (for example, `--pr 236`). Omitting it selects
the historical PR 224. The separate capture route accepts only PR 224.
The authored gallery
pixel comparator moves to eligible physical Common RTX. The failed hosted
observations and their original diagnostic selector remain available. Full-room
paired views, motion stability, presentation, audio and audiovisual acceptance
remain open in #114. [R3 decision](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7669085243)
