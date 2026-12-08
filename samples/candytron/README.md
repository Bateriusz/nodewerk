# Candytron: editable environment work in progress

NW-44 ([issue #113](https://github.com/Bateriusz/nodewerk/issues/113)) takes the
[original Farbrausch Candytron graph and source](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree)
as the structural reference. The authored half-open beat intervals and packed
render targets are documented in the [29-interval work map](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7465418543).
This editable draft is one stock Common composition with 14 scene sources,
20 of those intervals, and one independently generated marker score. It ends
at beat 216, tick 4,712,621 at 48 kHz (98.180 seconds). The complete demo is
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
ordinary Linux export and Studio round trip below cover the current 20-cue
draft. A prior [physical run of the diagnostic baseline](https://github.com/Bateriusz/nodewerk/pull/122#issuecomment-7474929565)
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
It declares the exact fourteen linked scene peers, this README, the build
helper and the local marker score. The declared NWAS digest matches the
master score node; the score and connected visual endpoint are both
4,712,621 ticks. When editing the score, regenerate its compiled NWAS
digest and keep both declarations and the connected endpoint in sync.
The standard existing lane independently verifies source, score, package
and ZIP; no sample helper is executed by CI. Enrollment is not qualified
delivery, final music approval, visual acceptance or release promotion.
The migration leaves all prior graph and score blobs unchanged.

## Opening cue: the color pass, beats 0–8

In `bunt.nwgraph`, the editable `film.production.screen_layers` multiplies
the already-tonemapped room by the source pass's RGB factor. In the
[pinned GenThree graph](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L1504-L1520),
this is **after** the viewport: the white `Flat`/texture and vertex diffuse
drive a destination-times-source blend, not a second light or an alpha fade.
The independent room-scale animation remains on label 8; the diffuse color
uses label 9 and [Spline 13](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3551-L3557).
The normalized Q16 rectangle is `[18,18,65536,65536]`; at 1920×1080 its
pixel-center coverage is columns 1–1919 and all rows. Column 0 is untouched.

**How the editable step keys were derived.** For each displayed 48 kHz
local tick `t` from 0 through 174541, map to source sample
`floor(147*t/160)`. The original [132 BPM transport](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/mainplayer.cpp#L81-L82)
truncates to 20045 samples per beat at 44.1 kHz. Compute Q16 beat as
`floor(sample*65536/20045)` and the [eight-beat spline input](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4210-L4215)
as that value divided by eight, rounded down. Evaluate the original five
signed Q16 knots at times 0, 0x3521, 0x7de2, 0xce45, 0x10000 using the
[nonuniform cubic and its endpoint tangents](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmisc.cpp#L454-L511).
Model the [intro's downward, single-precision x87 arithmetic](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/_startintro.cpp#L285-L294)
at each operation. Per channel, floor the result times 65536, add the
[original reset color](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L4465),
then [shift right 8 and clamp to 0–255](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genbitmap.cpp#L40-L49).

Keep the first sample of each distinct RGB8 run as a step key in the
child's production parameter; set each signed channel offset to
`256*code-65280` over the authored base of 65280. The 1,930 keys describe
one uniform multiplier, not pixels, camera motion, clip ordering or a
recorded signal. All 174,542 RGB triplets, packed R/G/B, hash to
`73d25f504aac4e4cbb36b425d1ff62549c14b50d047512f48d5741da0ddbba78`.
The first nonblack sample is 23089; white is [36225,47453), and the last
nonblack sample is 150881. At tick 87271 the factor is (0,19,218)/255.
Linear interpolation between the five original knots does **not** implement
this cubic. This is a fixed-tick model of the authored diffuse factor, not
an authenticated capture of original GPU color, gamma, filtering, or pacing.

The five original controls (signed Q16 words below, RGB only) remain the
source of the conversion. The native screen-layer contract has no cubic
input: the saved track exposes its rectangle, base color and the individual
step times and RGB offsets to Studio, **not five live cubic controls**.
To change an original knot or its timing, regenerate the step runs by the
rule above. Geometry, camera, scale animation, the other cues and audio
remain separate; no sequence of rendered frames is embedded.

| Time (Q16) | R | G | B |
|---|---|---|---|
| 0x0000 | -258305 | -262145 | -262145 |
| 0x3521 | 0 | 0 | 0 |
| 0x7de2 | -107009 | -60160 | -8704 |
| 0xce45 | -112385 | -15360 | -48384 |
| 0x10000 | -258561 | -262401 | -261121 |

**Opening checks and scope.** Full local FHD CLI exports of stock and modified
20-cue films differ in only the first primary DXIL blob and the two
source-dependent capability fingerprints. All 60 other DXIL blobs,
including first-cue Prepare/Refit, are identical, as are resources,
roots, init/frame programs, score, title atlas, and the 19 later cue
inputs. Studio save/reopen, change of a single factor key, restore and
re-export recovered the identical graph and package bytes. CPU checks
at the left edge and elsewhere distinguish late multiplication from
changes to depth, camera and the uncovered column. The Linux DXC archive
was checksum-pinned; its different version banner requires development
export mode. These are not shipping Windows or physical RTX results.

Derived from **fr-030: Candytron** by Farbrausch. The pinned project data
([CSL](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl),
[PAC](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.pac))
carry the upstream [CC BY 3.0 notice](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE);
this is a conversion to an editable Nodewerk track. The
[separately licensed BSD code](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/LICENSE.txt)
was consulted for semantics; no upstream code or media is bundled.

## `start004` return colors: three independent local phases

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

The child camera and scene are constant across these windows; only the
color changes. The stock clip `local_start` binds each window. There are
no extra cuts, copied scenes, alternate playback rate, or audio edits.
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

Only the source diffuse factor is reconstructed. It multiplies the current
stock scene at the existing output hook. The original actor, material,
FXBlur8/FXWideBlur/FXColor/FXMerge, and framebuffer gamma and quantization
are not recreated by this pass. In particular Spline 9 and 10 drive the
[label 42 actor transform](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2837-L2851),
not the room. No actor, substitute effect, texture, original media, engine
or CI change is included here.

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

## Known gaps

- Only bounded environment geometry, camera/light roles and timing are
  authored. The six opening environment children now use the centered
  unit-extents rule from
  [GenThree Cube](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmesh.cpp#L4320-L4329):
  tessellation counts are not dimensions. The cage correction changes no
  scene transforms, tracks, lights, shots or material values. Subdivided
  surface topology remains a separate comparison.
- Beats 184–200 link the original route's moving enclosure and separate
  foreground transform with independent stock panel geometry and three
  light roles. Actor geometry, texture passes and post are not included.
- Beats 200–216 use the same source `fx8_scene` environment with an independent
  fixed viewport and independent enclosure/foreground tracks from
  [Splines 67–69](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3826-L3838)
  and the [second render chain](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2204-L2234).
  The existing neutral geometry and lights are reused; the tracks use linear
  interpolation between source knots (not a qualified legacy spline evaluator).
  The two Layer2D passes, Crashzoom, textures and character remain absent.
- Held-up-vector windows approximate continuous camera roll; marker
  geometry and finite point proxies are not the original geometry or
  directional lighting. Projected material sampling, actor and pose,
  the remaining Layer2D passes, original post effects and original music are not
  delivered. Even the opening room does not yet reproduce the original
  camera-normal texture, its six filtered GlowRect operations, or the
  second camera-position/glyph material. The latter's authored projection
  (5.00274658 cycles per unit here) exceeds the existing UV error proof.
  No frequency reduction, ray clipping or replacement texture was used.
- No original media, geometry file, texture, fonts, code, or recording is
  included. The marker score is authored for this test, not a reconstruction
  of the original song. The graph's authored end and the intro executable's
  source quit predicate are different boundaries.
- The draft is technically enrolled under the new contract, but exact-head
  CI qualification and independent archive verification must succeed before
  calling any Windows delivery qualified. No physical RTX or audiovisual
  acceptance result is claimed.
