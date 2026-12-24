# Candytron: editable raster rooms and environment studies

NW-44 ([issue #113](https://github.com/Bateriusz/nodewerk/issues/113)) takes the
[original Farbrausch Candytron graph and source](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree)
as the structural reference. The authored half-open beat intervals and packed
render targets are documented in the [29-interval work map](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7465418543).
This editable draft is one stock Common composition with 17 scene sources,
23 of those intervals, and one independently generated marker score. It ends
at beat 248, tick 5,410,787 at 48 kHz (112.725 seconds). The complete demo is
not implemented. There is no final audiovisual acceptance claim.

## Open or compile

Open `samples/candytron/candytron.nwgraph` in Nodewerk Studio. Keep the
linked scene graphs and `neutral-clock.song.json` beside it. From the
repository root, in the documented toolchain, use the standard commands:

```powershell
python tools/nodewerkc.py validate samples/candytron/candytron.nwgraph
python tools/nodewerkc.py export samples/candytron/candytron.nwgraph out/candytron.exe --dxc (Get-Command dxc.exe -ErrorAction Stop).Source
```

The Windows command is the ordinary [whole-film build path](../../docs/whole-film-export.md).
Linux can export to NWP, not link or play the Windows executable. The
historical Linux exports and Studio round trips below cover their recorded
source revisions. The paired blue-room section describes the current CPU
qualification boundary. A prior [physical run of the diagnostic baseline](https://github.com/Bateriusz/nodewerk/pull/122#issuecomment-7474929565)
completed transport, but its visuals were rejected. That run does not
qualify the current image or executable.

The documented Windows helper uses only the ordinary compiler and stock
player checks; pass the SDK root and a build directory outside the editable
kit. From the repository root in the pinned Windows developer environment:

```powershell
.\samples\candytron\build.ps1 -SdkRoot . -OutputDirectory .\out\candytron
```

The generated `candytron.exe` and its export receipt are not checked into
source. The offline asset/transport checks do not prove physical playback.

## CI enrollment

`delivery.json` opts into the shared
[version 2 sample-local score contract](../../docs/ci/editable-release-samples.md)
introduced by [PR #126](https://github.com/Bateriusz/nodewerk/pull/126).
It declares the exact seventeen linked scene peers, this README, the source ledger, the build
helper and the local marker score. The declared NWAS digest matches the
master score node; the score and connected visual endpoint are both
5,410,787 ticks. When editing the score, regenerate its compiled NWAS
digest and keep both declarations and the connected endpoint in sync.
The standard existing lane independently verifies source, score, package
and ZIP; no sample helper is executed by CI. Enrollment is not qualified
delivery, final music approval, visual acceptance or release promotion.
The Bunt integration populated the first child. The start004 work adds a
room and a source-derived editable actor. The start003 increment adds a second
source-derived room and assigns the returning cue its own authored local
origin. Its grouped raster v6 graph adds the editable key-3 actor and its
two source lamps in both occurrences. The delivery inventory retains seventeen
scene graphs and the marker score. [start003 source mapping](SOURCE-MAP.md#start003-room-actor-and-returning-cue)

Start02 replaces the earlier room approximation in clips 05 and 12 with the
source-selected room, editable key-5 actor, two point lamps and grouped raster v7
filter. Its short return restarts the source clock at its own local origin.
The source map records the Farbrausch CC BY 3.0 data license, gizmo model and
animation credit, and measured geometry adaptation.
[Start02 source mapping](SOURCE-MAP.md#start02-room-key-5-actor-and-returning-cue)

Start01 replaces the corridor study in clips 04, 07 and 10 with the
source-selected room, editable key-4 actor, two directional lamps and grouped
raster v8. All three cues keep their global cuts and restart the original
actor, projected material and late color at their own local origins. The
source map records the cage attribution and the half-scale world-coordinate
conversion used to fit the established raster domain.
[Start01 source mapping](SOURCE-MAP.md#start01-room-key-4-actor-and-three-cues)

Clip 06 replaces the `start` corridor study with the animated look-at room
and two independently moving carriers. The carriers share one editable
72-placement bank, procedural mesh and material. Three ordered lights, the
projected room pass, the RGB pre-add and the late multiply run through the
existing raster and linked-film entry points. [Clip 06 source mapping](SOURCE-MAP.md#start-clip-06-room-and-repeated-carriers)

The three neutral 96×96 software-rendered controls in
[focused attempt 49289785392/1](https://github.com/Bateriusz/nodewerk/actions/runs/49289785392/attempts/1)
completed and showed both directional lights on the actor and room mesh
groups. Independent offline checks verified the actual Windows FHD direct
and complete master packages, including the three source clocks. Both that
attempt and [49282651959/1](https://github.com/Bateriusz/nodewerk/actions/runs/49282651959/attempts/1)
stopped at the first authored frame when its completion fence failed to
retire in time. Authored direct and linked image comparisons, native
playback and physical performance remain open under the
[R3 evidence disposition](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7699841646).

## Rotate Josie, beats 152–179.4375

Open `rotate_josie_fx.nwgraph` to edit the original one-level key-7 Babe cage,
the two-level pillow cage, the two `daten` transforms, or the creased room.
The actor and pillow retain their source triangle order. The two carriers
share one editable 72-placement bank, box and material. Their translation
curves remain independent. The viewport uses independent Euler and eye
curves, and the shared rotor moves all six ordered directional light rows.
The scene renders into the source 1024 × 1024 target and combines the
256 × 256 tinted RGB branch before the late multiply. The linked cut and
marker score keep their existing timing. The glyph-outline approximation,
original driver precision and authored native frame comparison remain
explicit boundaries. [Rotate Josie source mapping](SOURCE-MAP.md#rotate-josie-source-schedule)

## Water, beats 216–232

Clip 21 links `water.nwgraph` at master tick 4,712,621 and local tick zero.
The moving actor and room share Label 38. The actor holds key 7 while
following the rotation and both additive position curves from Label 31.
The ordered RGB8 filter and late multiply run on the original sample clock.
See the [Water source mapping](SOURCE-MAP.md#water-source-schedule).

The first 20 clips retain their original bounds. The marker score adds one
710 Hz note at the cut. The first 21 clips include 16 raster intervals and five
environment studies. The water
surface, skeletal motion, moving light directions, original font, music,
native playback and visual comparison remain open.

## Bday, beats 232–245.375

Clip 22 opens the inward room at tick 5,061,704. Open `bday.nwgraph` to
edit the subdivided box, two texture passes, point light and fixed camera.
The room holds its initial scale. This is one layer of the original shot.
The 729 Hz marker identifies the cut.
See the [source ledger](SOURCE-MAP.md#bday-room).

## Zusammenbruch, beats 245.375–248

Clip 23 keeps its original half-open window [5,353,516, 5,410,787).
Open `zusammenbruch.nwgraph` to edit the inward room, its Spline 48 turn,
the fixed camera, four ordered source lights and the two room material passes.
The direct 9/16-texel blur seed feeds two stored diamond passes, then the
source subtract-tint and additive merge. As in the
[reviewed isolated study](../../references/farbrausch/studies/candytron/zusammenbruch1/README.md),
the actor is not recreated, the material and `030` outline are approximations,
and the post chain sees only the room. This improves the existing linked cut;
six later intervals are still unlinked. The parent composition and its
development marker score are unchanged; the visual experiment uses separate
silent timing metadata, not this marker score. See the [source ledger](SOURCE-MAP.md#zusammenbruch-room).

## Paired blue room, beats 184–216

Open `blau_raum_fx8.nwgraph` or `blau_raum_fx8_2.nwgraph` to edit the
source-selected key-5 actor, shared pillow mesh, inward room and their
hierarchical transforms. Both graphs contain the complete seven-placement,
fourteen-draw scene, five procedural image owners, two directional lamps
and one world-space point lamp. The room applies its signed position scale
after subdivision while retaining its normal, UV and index channels.

The first cue uses the source tension/continuity curves and moving eye;
the second uses its own curves and fixed viewport. Both preserve the
147/160 sample clock, sixteen-beat cuts, 1024-square scene target and
128 × 64 RGB branch. The branch retains the two quarter blurs and four
radial Crashzoom passes. Presentation-domain Merge and every late color
layer store logical RGB8 values separately; the second cue applies add
before multiply. The RPT7 aspect words bind centered 4:3 presentation.

At the paired blue-room revision, 15 of 20 intervals used raster scenes. The fresh
`farb`/`rausch` polygon outlines approximate the original Arial/GDI text.
Evidence for that revision covers source geometry, finite CPU preparation and both
independent readers of the complete FHD structural catalog. That film retained
all twenty intervals and 445 unchanged peer/compositor source roles. Production
shader compilation and native observation qualification continue separately.
[Paired blue-room source mapping](SOURCE-MAP.md#paired-blue-room-source-schedule)

## Opening cue: procedural Bunt raster, beats 0–8

The first child, `bunt.nwgraph`, is byte-identical to the editable leaf in
[`samples/candytron-opening`](../candytron-opening/README.md). It replaces the
earlier hollow-room approximation with the source-derived procedural raster
graph from [PR #171](https://github.com/Bateriusz/nodewerk/pull/171). The existing
master consumes it over `[0,174542)` at local start zero. Its later nineteen
clip inputs, cuts, marker score and final endpoint are unchanged.

The fifteen typed nodes retain the original two subdivision steps and their
source ordering, signed box scale, nested SRT transforms, camera and point
light. GPU initialization generates the mesh, six-GlowRect image, procedural
`030` glyph image and eight mip levels. Frame execution performs the two
ordered material passes, including camera-normal and camera-position UV
inputs, followed by the inherited late RGB multiplier. The standard film
linker relocates the child resources and keeps the ordinary global compositor
and one final Present. No playback of a recorded reference is involved.

The first cue uses the source 4:3 view centered in Full HD at
`(240,0,1440,1080)`, with black side bars. This is a declared framing adaptation.
The saved `030` glyph uses original polygon contours written for this
reconstruction and fixed 4×4 coverage. The start003 and start004 rooms use
the same 4:3 framing adaptation.

The late multiplier still follows the independently traced source color pass,
including 1,930 step keys. Its 48 kHz tick maps to source sample
`floor(147*t/160)`, then to the truncated 20,045-sample beat at 44.1 kHz. The
five authored signed Q16 color knots use the original nonuniform cubic and
endpoint tangents before conversion to RGB8. The 174,542 RGB triplets hash to
`73d25f504aac4e4cbb36b425d1ff62549c14b50d047512f48d5741da0ddbba78`.
The saved keys are editable; changing an original cubic control requires
regenerating these keys. See the [source ledger](SOURCE-MAP.md) for source and
consumer references.

The shared opening's separate A/SDF/B/A fixture compares direct and linked
output and includes a changed mesh/image variant and a repeated first scene.
Its success must be observed on the actual candidate. A compiled shader,
valid package or successful artifact upload alone is not native image proof.
The full linked film additionally needs its own Windows delivery and
physical playback assessment. No original-image parity or audiovisual
acceptance is claimed for this draft.

Derived from **fr-030: Candytron** by Farbrausch, pinned to
`farbrausch/fr_public@8c8f82c2ae01133370e649bbc05916e7aceecadd`.
The [project data](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE)
carry CC BY 3.0; source-derived parameters have been translated to an editable
Nodewerk graph. The separate [GenThree code](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/LICENSE.txt)
uses BSD terms, with the topology adaptation's notice retained in
`tools/nw06_raster_mesh.py`. No original font, bitmap, release executable or
soundtrack is embedded.

## `start004` raster room, actor and three local phases

The existing `start004.nwgraph` uses the source-selected procedural raster
room introduced by [issue #184](https://github.com/Bateriusz/nodewerk/issues/184)
with ordinary subdivision, nested SRT and two-pass material operators.
The separate [issue #194 lighting promotion](https://github.com/Bateriusz/nodewerk/issues/194)
introduced the reviewed static directional plus point source through v2.
[Issue #203](https://github.com/Bateriusz/nodewerk/issues/203) adopts the finite
source RGB filter through `nw.render.raster_passes@3.0.0`, using the shared
operator from [PR #202](https://github.com/Bateriusz/nodewerk/pull/202).
The current child uses `nw.render.raster_passes@5.0.0` for two independent
groups. The primary `actor_surface` node is an editable `nw.mesh.indexed_cage`
with the static Babe key 10 pose and two subdivision passes. Its reflection
and UV0 materials, the occurrence-local Label 42 transforms and the reviewed
specular rows remain the same. The auxiliary group retains the projected
raster room. In Studio, select `actor_surface` and edit the `recipe` parameter.

The cage derives from the mesh in Farbrausch's *fr-030: Candytron*, with
modeling and animation credited to gizmo. The conversion poses the source
geometry in object space and preserves the visible face rings and UV0.
Nodewerk derives normals and chooses triangulation through its generic cage
operator. The editable source carries the cage rather than the original
packed mesh or already triangulated geometry.
[Pinned mesh and project notice](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data) · [Original credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/fr030_final_readme.txt#L24-L32) · [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)

The current child has 388,579 bytes and SHA-256
`7e8cd5e81913b59c34b58957448530993e468130b98f4bf60c4198e443302b8b`.
The historical v4 section actor child has 243,376 bytes and SHA-256
`76dc95d8b3f294eab111d4f3b78f59a4596d7fc03a69bfadfe1b5d26c66c7837`.
The historical v3 child has 229,136 bytes and SHA-256
`168adfbb4a36140a6b7a5280df357a7a38ed7e74a41a1398f0b50d644b8f7617`.
It equals `fixtures/nw06/raster-spatial/source-filter.nwgraph` with only the
two output settings projected from 64×48 to the authored 1920×1080.
The fixed 228,651-byte mixed-light v2 source remains independently pinned in
`fixtures/nw06/raster-lighting/source-room-linked.nwgraph` at SHA-256
`c60926656921fc80d2e819bbb79e34fc5c106e07cff4b736eb1c30d315d045f1`
for the legacy comparisons. The master still refers to the same child name
at the same three cuts.

The directional light preserves the source-derived world emission, diffuse,
ambient and amplitude. Separately, the point position
`(3.407501220703125,4.40447998046875,-0.3730371594429016)` includes its common
parent transform; its range, color and amplitude retain their previous values.
The old point-only projection fixture remains unchanged for historical and
legacy compatibility checks. See the [lighting recipe](../../docs/nw06-raster-lighting.md)
for the editable parameters and the bounded ambient/diffuse contract.

The signed (1,2,2)-tessellated box receives two alpha-1 subdivisions with
smooth-sine normals. Its three room transforms retain the original order;
this branch has no Bunt animated X scale. Pass 0 uses camera-normal UVs for
the six GlowRects. Additive pass 1 uses camera-position UVs for the procedural
glyphs, with the source-authored rational-clock X translation before wrap.
Its complete signed Q16 value moves from 32750 to -67347 using nearest-even
rounding. The existing Y/Z values and static fallback remain. The fixed
camera uses the same centered `(240,0,1440,1080)` viewport in FHD.

### Finite source RGB filter

The editable `rgb_filter` string seeds a 128×64 RGB branch from the current
room frame. It applies these five ordered four-tap passes, subtracts the
RGB8 tint `[196,139,215]`, applies output gain, then adds the branch to the
preserved room before the existing Spline 11 layer. Input and output gain
codes are 256 and 212; gains and tap weights use the shared code/255 rule.

| Pass | Four offsets in quarter pool texels | Weight code per tap |
| --- | --- | ---: |
| 1 | `[-10,0]`, `[-2,0]`, `[6,0]`, `[14,0]` | 64 |
| 2 | `[0,-10]`, `[0,-2]`, `[0,6]`, `[0,14]` | 91 |
| 3 | `[-3,0]`, `[3,0]`, `[0,-3]`, `[0,3]` | 64 |
| 4 | `[-6,0]`, `[6,0]`, `[0,-6]`, `[0,6]` | 64 |
| 5 | `[-12,0]`, `[12,0]`, `[0,-12]`, `[0,12]` | 102 |

The [shared filter contract](../../docs/nw06-raster-spatial.md) specifies
exact clamped sampling, the two RGB8 rounding/saturation stores per tap pass,
the final grade and the order relative to the late layer. This source uses
two 128×64 RGBA8 scratch textures, totaling 65,536 raw bytes, and six added
dispatches per selected frame. Their extent stays fixed in every output
profile. The ordinary Common implementation uses no optional shader-int64
operation or cross-frame filter state. Geometry, lights, camera, projection
clock, late multiplier, master schedule and procedural audio are preserved.

### Three local phases and the retained late layer

The same editable room child serves the original `start004` intervals
[8–24](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4201-L4208),
[85.1875–86](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4443-L4450),
and [87.4375–88](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4434-L4441).
Each original branch restarts Spline 11 over its own interval. The child
uses one editable stock step track in three disjoint local windows:

| Master clip | Global 48 kHz interval | Child-local interval | RGB8 runs |
|---|---:|---:|---:|
| 02 | [174542, 523625) | [0, 349083) | 1510 |
| 08 | [1858595, 1876322) | [349083, 366810) | 1313 |
| 11 | [1907685, 1919957) | [366810, 379082) | 1250 |

The room geometry and camera are constant across these windows. The projected
material X and late color each follow their own source-selected track. The
stock clip `local_start` binds each window. There are no extra cuts, copied
scenes, alternate playback rate, or audio edits.
Keeping the first local window for either short return would miss its
original normalized phase.

Use the same global 48 kHz → source 44.1 kHz → Q16 conversion described
above. For each phase, subtract the interval's Q16 beat start before
dividing by its own beat width. Divide before evaluating the
[pinned four Spline 11 knots](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3541-L3547)
using its authored tension `0x13600` and zero continuity/bias. Add the
reset RGB `0xff00` from the original render loop and quantize/clamp as for
the opening color. The layer uses the same white source and [rectangle
following the original FXMerge](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2883-L2889).
The three expanded modeled RGB8 byte stream digests, in master order, are:

- `10c5fe1c029c634869202542a249f26b72305d4accf7b2df5419bf25b561f8e6`
- `e6b86abc65d012b89f140d980b954122a81c90e0f5b69c27b71feb3061dd9082`
- `91f667e2dc12e9c28d1e9d4bbb146dfd7a0cbe90509a10c8dae79702e3200ecb`

The unchanged source diffuse factor multiplies this raster room at the
existing output hook. Production retains the actual Spline 11 layer; the
constant-white material-motion witness is a separate comparison input.
The finite RGB branch represents the selected filter recipe; it does not
establish complete original FXBlur8/FXWideBlur/FXColor/FXMerge fidelity.
Original framebuffer gamma and original-driver quantization remain
incomplete. The glyphs use an independently authored polygonal
substitution for Arial. Spline 9 and 10 drive the
[label 42 actor transform](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2837-L2851),
and their reset and phase follow each of the three occurrences. The
section recipe comes from the source with animation off and phase zero.

The existing lighting witness retains its 22 observations on its fixed
source. The projection witness retains 23 frames in seven sessions: nineteen
mixed-light v2 room controls, two independent neutral v1 controls, and the
historical v3 direct/master pair. Its two extra v2 colored packages
preserve the old compiled-role and output-IR comparisons without adding
captures. The v3 pair requires exact direct/linked equality and separate
source/ownership/shader checks. Comparing v3 color against v2 white is only
cross-version sanity; it cannot isolate the late multiplier or prove filter
accuracy. The 360-second historical work deadline and existing fence bounds remain.

The explicit Windows source route follows that observation with the actor
proof on the same reader. It observes the neutral edit and restore first,
then byte-compares the retained direct frames at each of the three source
occurrences with the corresponding linked frames. Its four sessions share
one 360-second deadline, including evidence sealing and cleanup. The
artifact records the exact source and attempt, compiler and reader identities,
and the shader replay and frame comparisons.

These are required candidate checks, not a record of a new Windows or native
pass. Historical point-only and mixed-light results remain bound to their
tested sources. Current Windows export/archive verification, full image,
soundtrack and physical audiovisual acceptance remain separate obligations.
Full-production acceptance under #113 remains open.

### Direct and whole-film export profiles

The two output settings may project a direct child to FHD or QHD. Direct UHD
needs a 132,710,400-byte display buffer and exceeds the existing 67,108,864-byte
ordinary buffer bound; valid source dimensions do not grant the separate
native-UHD exception. Package/PE export must reject that direct transaction
without publishing either artifact. The complete master uses its existing
whole-film CFA1 output contract for all three profiles.

| Ordinary source route | Output extent | Admission contract |
| --- | --- | --- |
| Direct `start004.nwgraph` | 1920×1080 | FHD package and Windows PE |
| Direct `start004.nwgraph` | 2560×1440 | QHD package and Windows PE |
| Direct `start004.nwgraph` | 3840×2160 | Reject the oversized standalone output buffer |
| Complete `candytron.nwgraph` | FHD, QHD, UHD | Existing whole-film package and Windows PE route |

For a complete UHD executable, keep the current master and its peers intact
and let the ordinary composition profile perform the extent projection:

```powershell
python tools/nodewerkc.py export samples/candytron/candytron.nwgraph out/candytron-uhd.exe --render-profile 2160p --dxc (Get-Command dxc.exe -ErrorAction Stop).Source --film-build-dir out/candytron-film-build
```

The film linker configures a separate ordinary audio-enabled film player,
embeds the one complete package and runs that player's `--verify-assets`.
It cannot reuse the procedural Studio template's audio-disabled configuration.
The existing authoring tests retain their neutral cases and exercise the real
current-source Studio edit/restore, all three current-master packages, direct
FHD/QHD PEs, the direct-UHD rejection and a complete current-master UHD PE.
Production independently verifies its current-main FHD/QHD/UHD downloads;
neither offline route is native visual or physical acceptance.

## `start`: an editable camera path for beats 72–84.5

The sixth clip's camera looks at a fixed point. Its eye, however, follows
[Spline 16](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3567-L3572),
added to the [reset position of viewport 47](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4468)
at normalized time [within this cut](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4217-L4225).
The saved `position_track` refines the old 33 uniform samples. The target,
up vector, lens, carrier motion, geometry and master clock are untouched.
This converts Farbrausch's [CC BY 3.0 project data](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE);
it models the [spline evaluation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmisc.cpp#L429-L514)
and [look-at mode](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genfx.cpp#L69-L129),
not binary-identical legacy arithmetic or rendered pixels.

**To regenerate the position keys:**

1. Read the four signed-Q16 XYZ triplets and reset from the links above;
   their Q16 time words are `0, 0x415f, 0xc791, 65536`. Use a cubic
   Hermite interpolant in binary64 with zero tension, continuity and bias.
   The slope at an interior knot is the secant **across both neighbours**
   divided by their actual time interval. Each endpoint uses its adjacent
   segment's secant. Multiply slopes by each segment's own width in the
   Hermite evaluation. Add the reset, then scale XYZ by `(-0.1, 0.1, 0.1)`.
2. Let `N = 272722`. Evaluate the ideal eye at phase `65536*t/N` for
   each integer local tick. Anchor the exact four source values at nearest
   local ticks **0, 69641, 212602, 272722**. The first three are visible;
   the last is a stored interpolation endpoint, not an additional frame.
3. For each adjacent pair of anchors, linearly interpolate their values.
   Compare to the ideal eye at every enclosed tick using Euclidean distance
   in scene units. When the largest distance exceeds **0.00045**, insert
   the ideal value at the earliest tick attaining that maximum and repeat
   on each side. The resulting 137 XYZ keys use stock linear interpolation;
   moving a key in Studio changes the actual packed camera data.
4. As a second check, convert each of the 272,722 *displayed* local ticks
   to the original clock: `sample = floor((1570874+t)*147/160)`,
   `beatQ = floor(sample*65536/20045)` and
   `phaseQ = clamp(floor(2*(beatQ-72*65536)/25), 0, 65536)`.
   The two interior knot crossings are the same ticks as in step 2.
   Evaluate the same binary64 Hermite curve at `phaseQ` and compare
   against decoded float32 key values and float32 linear interpolation.
   This checks clock quantization separately from approximation of the
   continuous curve. It is not a GPU execution or an x87 rounding model.

| Maximum position error over the cut (scene units) | 33-key baseline | 137 keys |
|---|---:|---:|
| Authored keys against the ideal continuous-time curve | 0.028668 | 0.000445 |
| Float32 interpolation model against the quantized-clock curve | 0.028875 | 0.000692 |

The cue's NFS1 scene payload grows by 104 twenty-byte key records
(7,348 to 9,428 bytes). `FilmPrepare` still uses one group and 1,280 bytes
of cue scratch: one camera lane does at most eight binary-search iterations
instead of five; this is not a per-pixel cost. The ordinary local FHD
development packages have identical 61 DXIL blobs, root signatures,
init/frame programs and audio. No new shader, operator, image claim,
physical timing or `#146` projection capability is implied.

## Blue-room walk, beats 120–136: late color

Clip 15 (`blau_raum_fxs.nwgraph`) keeps the editable environment study and
restores the original late multiply. The
[ordered source layers](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3275-L3285)
use `blender` (multiply from white) followed by `blender_white` (add black).
Only the first receives the
[Spline 46 callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4287-L4294).
The second adds zero and needs no stock pass. The RGB mask begins at
(88,88,101)/255, reaches white, and closes to black before the next room.

One existing Common screen layer stores 31 editable linear RGB keys over
master ticks `[2618123,2967206)`, child ticks `[0,349083)`. The source
[knots](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3709-L3714),
[nonuniform cubic](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmisc.cpp#L454-L515)
and Q8 conversion define the portable reference. At local tick `t`,
`sample = floor((2618123+t)*147/160)`,
`beatQ = floor(sample*65536/20045)` and
`phaseQ = floor((beatQ-120*65536)/16)`.
After the spline and RGB8 clamp, the compact table differs by at most
one code value per channel at any active tick. The layer uses the original
normalized rectangle in the current study's output viewport; this is not
a reproduction of the legacy viewport, blend-driver, or x87 behavior.
The omitted blur fork, animated actor and original soundtrack remain
outside this increment. Camera, geometry, light roles, other cuts and
marker audio are unchanged. Edit the child in Studio and export the
linked `candytron.nwgraph` master; standalone screen-layer child export
is not an admitted route.

## Blue-room rotation, beats 136–152: ordered tint and flash

Clip 16 (`blau_raum_fx0.nwgraph`) retains the existing editable room
study, camera, and light proxies. It restores the two late color layers
from the [original constructor](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3187-L3197).
Label 9 (`blender`) multiplies by its animated white-base color; Label 29
(`blender_white`) then adds its animated black-base color. The
[callback](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4302-L4312)
adds both `Spline_51` and `Spline_52` to the **same** Label 9 color before
conversion. It adds `Spline_53` to Label 29. The signed Q16 multiply
factor is `65280 + S51 + S52` with a single final RGB8 clamp, not two
multiply passes or a clamp on either summand. The additive factor is the
clamped RGB8 conversion of `S53`. The source
[keys](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3732-L3755),
[spline interpolation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmisc.cpp#L454-L515)
and [RGB8 conversion](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genbitmap.cpp#L40-L46)
are the reference for these factors.

The linked master owns ticks `[2967206,3316289)` and the editable
child owns `[0,349083)`. For child tick `t`, compute
`sample = floor((2967206+t)*147/160)`,
`beatQ = floor(sample*65536/20045)`, and
`phaseQ = floor((beatQ-136*65536)/16)`.
The two stock Common linear tracks use 50 and 31 keys. An all-tick
comparison to the source spline model gives at most one RGB8 code of
error per factor channel. Both layers use the original normalized inset
`[18,18,65536,65536]` in the current study's output viewport. The child
starts black; at tick 157470 its multiply factors are `(60,163,255)`;
at tick 182217 its additive factors are `(209,209,145)`. The final
active tick has multiply factors `(7,7,7)` and zero additive.

This is a linked Common screen-layer study. It does not reproduce the
earlier original blur and merge, actor motion, legacy framebuffer alpha
or viewport behavior, or original soundtrack. The master timing and
marker score are unchanged. Edit this child in Studio and use the
linked master for ordinary export; standalone screen-layer child
export is not admitted.

## Known gaps

- The remaining environment-study children contain bounded environment
  geometry, camera/light roles and timing. The five opening environment
  children use the centered
  unit-extents rule from
  [GenThree Cube](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmesh.cpp#L4320-L4329):
  tessellation counts are not dimensions. The cage correction changes no
  scene transforms, tracks, lights, shots or material values. Subdivided
  surface topology remains a separate comparison.
- Beats 184–216 now use the paired source-derived raster graphs above.
  Their exact Arial/GDI coverage, original-driver numerical fidelity and
  rendered native comparison remain open. The earlier neutral environment
  studies and their observations describe historical graph inputs.
- The remaining held-up-vector studies approximate continuous camera roll
  and use bounded marker geometry and light proxies. Source actors,
  projected materials and post effects are covered by the specific raster
  cues documented above. The first raster cue represents its
  camera-normal GlowRect material and second camera-position/glyph pass;
  its fresh glyph contours, numerical compatibility and rendered appearance
  remain explicit comparison boundaries.
  No frequency reduction or ray clipping was used to replace the first cue’s
  actual raster sampling.
- No original media, geometry file, texture, font file or recording is
  included. The separately licensed topology adaptation is identified above.
  The marker score is authored for this test, not a reconstruction
  of the original song. The graph's authored end and the intro executable's
  source quit predicate are different boundaries.
- The draft is technically enrolled under the new contract, but exact-head
  CI qualification and independent archive verification must succeed before
  calling any Windows delivery qualified. No physical RTX or audiovisual
  acceptance result is claimed.
