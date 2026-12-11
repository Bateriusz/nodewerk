# Colored channels15 native witness

Stage A of [support issue #180](https://github.com/Bateriusz/nodewerk/issues/180)
uses `tools/ci/channels15_native.py` and the existing Bunt/Theta
`nodewerk-studio-preview` presented-output reader. It adds no reader build,
player API, retained renderer, workflow, job or verdict format. The existing
`windows-native-proofs` job owns the execution and its normal completion
receipt. A caller failure remains a failure of that selected owner.

Stage B [#186](https://github.com/Bateriusz/nodewerk/issues/186) extends this
same caller with the ordinary static-mesh/source15 consumer. Stage A+B retains
eight captures in six sessions. Stage C
[#193](https://github.com/Bateriusz/nodewerk/issues/193#issuecomment-7615679937)
adds the finite affine/source15 consumer: Stages A+B+C require 13 captures in
eight sessions. Stage D
[#199](https://github.com/Bateriusz/nodewerk/issues/199#issuecomment-7617993899)
adds independently selected light kinds and shadow policies. The complete
invocation requires **16 captures in ten sessions**, under the same
360-second deadline and 20-second cleanup reserve. This document states the
required contract; it does not record a successful Windows Stage D observation.

## Source and reader identity

The caller checks the requested revision, current Git commit/tree and the
checked plan's source and native owner. The engine, compiler, schema and
fixture inputs must match the checkout. `theta_raster_witness.eligible_reader`
authenticates the completed Bunt reader build, its executable bytes, pinned
DXC, toolchain receipt and bootstrap provenance. A later Bunt diagnostic
failure does not invalidate a completed reader build; it still fails its own
selected check.

The neutral, edited and BWSquare sources are copied byte for byte from the
registered fixtures. Each is compiled by the ordinary `nodewerkc
compile-package` command, with the canonical native source identity and
pinned real DXIL required. The caller reconstructs the complete source
program using the compiler's recorded roles and actual package bytes. Every
resource, root, parameter, initialization command, frame command, role and
source HLSL hash must agree. These records are preserved with the source,
package and report hashes, run ID and attempt, commit and tree, and observed
adapter. Reconstruction and source identity do not themselves prove pixels.

## Stage A: four captures in three sessions

Every frame is 64 by 64 at local tick zero: 65,536 bytes of RGBA32F. All
channels must be finite and in `[0,1]`, and alpha must be one.

| Session | Capture | Required comparison |
| --- | --- | --- |
| S0 | Ordinary neutral graph | Four frozen 8 by 8 interior color regions and one uncovered base point. |
| S0 | Ordinary in-place load of the edited graph | Same allocations, table and dispatch program; exactly one changed Work shader; full bank initialization, reused resources and the edited first color. |
| S1 | Edited graph in a fresh reader | Every byte equals S0's edited output and the full image differs from the original. |
| S2 | Ordinary BWSquare producers with a final-output probe | Sixteen frozen packed level-0 texels, each presented in one 16 by 16 cell and checked over its 8 by 8 interior. |

The source-specific probe changes only the final `RasterOutputCS` DXIL and its
explicit diagnostic identity. It loads the existing image3 binding at level
zero. The ordinary 1024 by 1024 producer, every other shader, resources,
initialization, graphics work, mip chain and frame commands are unchanged.
The evidence records both ordinary and diagnostic package, HLSL and DXIL
hashes. The diagnostic package is excluded from product delivery.

The packed native observations cover black/white interiors, nine one-axis
fractional edges and a two-axis corner. They expose 8-bit codes. Independent
portable source controls check the underlying 15-bit values; the native
capture does not expose those hidden low bits. The ordinary minified display
still uses the multipart consumer's legacy packed 8-bit mips. Source material,
source mips, lighting, retained geometry and full Gen2 parity remain outside
Stage A.

## Stage B: four ordinary static captures

The exact three R1 graphs and their UTF-8 LF hashes are bound by
`fixtures/graphs/channels15/static-lit-spec.json`. Its scalar controls remain
the proposed values from the approved design, not tolerances fitted to an
observed GPU. Each package uses the ordinary retained v3 compiler path;
Stage B does not replace a final shader or upload an image or vertex array.

| Session | Capture | Required comparison |
| --- | --- | --- |
| S3 | Neutral static consumer, 96 by 96 | Four exact color regions, base point and six anisotropic panel controls. Lighting clamps in LDR before post-light MUL2. |
| S3 | In-place edited neutral, 96 by 96 | Only the first authored stripe color and its Work shader change. Full INIT replays; edited and unchanged main regions retain their frozen controls. |
| S4 | Cold edited neutral, 96 by 96 | All 147,456 RGBA32F bytes equal the hot edit and differ from the original. |
| S5 | BWSquare static six-cube assembly, 256 by 192 | Eighteen frozen source pixel controls, finite UNORM8 output, grayscale and opaque alpha. |

The neutral panel allowance is one code; source controls allow two. The
neutral main regions are exact codes with float representation within 2e-6.
All pixels are checked for finite, bounded, opaque UNORM8 values. An edited
panel is not compared with stale original-color expectations. Every semantic
callback runs before another render or reload; hot/cold mismatch stops before
the source session. A first mismatch retains its bytes and fails the caller;
it does not authorize changing expectations or increasing the deadline.

Stage B reads 1,228,800 bytes; Stage A+B reads 1,490,944.
Source15 mips, authored UV0, the fixed four-tap sampler and existing light/post
states are exercised through the normal player. The inspection camera/light
settings do not reconstruct full Generation 2 lighting, animation or film
fidelity, and these fixtures are not shipping Theta dependencies.

## Stage C: five affine motion captures

The exact two motion sources and independent controls are bound by
`fixtures/graphs/channels15/motion-lit-spec.json` and the approved #193 R2
design SHA256
`9c6fcf18e220b3ca18fb0872ad67f76b3e42a3c9e09b812dc3ccd62534793244`.
Both are ordinary `nw.scene.affine@2.0.0` /
`nw.render.retained_passes@5.0.0` graphs. They retain the v3 resource and draw
plan, initialized geometry and source15 image stages. Only the camera and
shadow vertex roles evaluate the new motion and shared rational clock.

| Session | Ordinary source and local ticks | Required comparison |
| --- | --- | --- |
| S6 | `neutral-motion-lit.nwgraph`, 96×96; 6000 → 21000 → 6000 | Frozen pixels at both unique times; first and third complete RGBA32F buffers equal; B differs; no reload, stable allocations and retired seek. |
| S7 | `bwsquare-motion-source.nwgraph`, 256×192; 85434 → 114782 | Both source captures satisfy their frozen controls and the ordinary source/package reconstruction. |

Stage C reads 2,015,232 bytes; the Stage A+B+C prefix reads **3,506,176 bytes**.
All eight earlier captures and their predicates remain required. Every pixel
must be finite, bounded, opaque UNORM8. The 41 selected interior controls
across the four unique images allow two 8-bit RGB codes; alpha is 255 and the
base pixel `(2,2)` is black. These independent R2 expectations include the
correct inherited directional attenuation endpoint, `rotation(turns)[2]`;
point attenuation and both shadow origins retain authored light positions.
No tolerance is fitted to a new device observation.

The existing capture helper names files by tick. On the first semantic
callback, preserve A as `motion-neutral/first-6000.rgba32f` and hash those bytes before
submitting B. Compare the third capture with that preserved file. Comparing
the final tick path with itself would not establish a repeated frame. Each
callback completes every predicate before another render or session; a
neutral failure prevents the source session and retains the original failure.

The no-INIT-replay claim combines source/package ownership with the existing
execution path. `PackagePlayer::initialize` rejects a second ordinary
initialization and calls `RunInitializationInstructions`; `renderAtTick`
executes the frame instructions. Source reconstruction proves the frame body
and its one owned INIT bank. S6 has no load/reload command and requires stable
resource allocations, no post-initialization allocation violation, matched
package identity, retired fences and exact repeated output. Existing
`executed_init_dispatches` and `skipped_init_dispatches` describe reload events;
they are not a global per-render INIT counter. No new counter is introduced.

Portable controls retain 66 clock/source-animation cases, all 18 existing
static source pixel controls and the independent motion pixel/ray reference.
They discriminate stale time, omitted model/common motion, wrong common sign,
clamp instead of repeat, static normals, reversed stages, static shadow
geometry and the old directional-attenuation endpoint. These are scoped
numeric/source checks. Existing Stage B hot-edit/cold-byte equality continues
to own the native full-INIT-reload comparison; Stage C proves time and seek
behavior without adding a motion hot-edit session.

The six-cube source covers the selected Transform585/589 hierarchy and
camera590 at beats `[48,64)`, with inspection lights. The complete seven-branch
scene, full 609-beat Theta fidelity, physical rendering and #191 startup
investigation keep their separate scope and evidence.

## Stage D: three independent two-light captures

The exact three source6 graphs and all 48 portable pixel controls are bound by
`fixtures/graphs/channels15/two-light-spec.json` and the approved #199 R2
design SHA256
`f57d68854a365c41ca7b9d431df3b54490cc7aecbce717f08547a148e80c4f76`.
`nw.render.retained_passes@6.0.0` accepts two ordered light rows. Each chooses
point or directional illumination and an explicit JSON boolean `shadow`.
The source compiles to the existing RDL5 wire table, 40 resources, ten roots
and 16 draws, including all twelve existing shadow draws. An unshadowed light
omits shadow texture reads from its pixel role; this does not omit GPU draws.

| Session | Ordinary source and local ticks | Required comparison |
| --- | --- | --- |
| S8 | `neutral-two-point.nwgraph`, 96×96; 6000 | Twelve frozen controls distinguish the first shadowed and second unshadowed point light. |
| S8 | In-place `neutral-two-point-edited.nwgraph`; 6000 | Both shadow flags change. Exactly pixel roles 2027 and 2029 change; the ordinary reload executes all 25 INIT dispatches, skips zero, reuses resources and does not recreate the device. Twelve edited controls must pass before the cold session. |
| S9 | Cold `neutral-two-point-edited.nwgraph`; 6000 | All 147,456 RGBA32F bytes equal the hot edit and differ from the original. |

Every pixel is finite, bounded, opaque UNORM8; each selected RGB control
allows two codes, alpha is 255, and `(2,2)` is black. Stage D adds 442,368
bytes, bringing the complete invocation to **3,948,544 bytes**. All thirteen
prior captures and all their predicates remain required. Both neutral
packages use the ordinary compiler and full source/package reconstruction;
the flag edit must preserve every resource, parameter, root, INIT and FRAME
command, shader binding and role count. The only changed HLSL and DXIL roles
are the two light pixel roles. Reload assertions use the existing helper and
counters, including full INIT replay for a frame-only pixel shader edit.

The authenticated `bwsquare-two-point-source.nwgraph` retains authored
Light583 (unshadowed) and Light587 (shadowed), common Transform589 and the
selected six-cube geometry. Its ordinary source, Studio, real DXIL, export,
reader and replay checks remain required. Its two-point native source
capture is deferred to production adoption; the existing Stage C source
captures retain their inspection lights and do not prove this new light pair.
All three graphs remain nonshipping reference sources. No third package is
built by this native invocation.

R2 narrowed the proposed native extension before its first execution.
The authenticated #198 run `48760494933/1` took 255.547 seconds for the
existing thirteen captures, leaving 84.453 seconds before the 340-second
work cap. Its motion-package file timestamps have two-second resolution;
the observed 32-second intervals bound an indicative preparation allowance
of less than 34 seconds per ordinary package. Two such packages plus the
observed post-package window of less than four seconds give a **72-second
planning allowance**, an estimated total of 327.547 seconds and 12.453
seconds of work margin. This is a one-run proxy, not instrumented compile
timing or a performance guarantee. It assumes no cross-package shader cache.
Three proposed packages would require about 96 seconds of preparation alone,
so the approved native selection contains only the neutral hot/cold pair.
The 360-second whole deadline still includes the 20-second cleanup reserve;
expiry fails the selected owner without retrying or relaxing the controls.

## Deadline and first failure

One six-minute command deadline includes input checks, ordinary exports,
source reconstruction, probe compilation and all capture sessions. Twenty
seconds are reserved for the existing reader cleanup. Commands and sessions
consume the remaining budget; a new phase receives no fresh budget. The
shipping fence timeout is unchanged.

The existing capture helper checks the completed readback and calls a
caller-supplied semantic predicate before a reload or another render. An
incorrect first neutral region therefore stops before submitting the edited
frame. Every capture is checked before the next submission. Cold-byte
mismatch stops before the BWSquare session. The first reason, phase, available
bytes, events, stderr and command logs survive cleanup; expiry does not turn
into a GPU result or a successful unsupported case. There is no retry loop.
Events are sealed on entry to cleanup. On the successful path, this already
includes the verified shutdown and completed pipe drain. Cleanup waits and the
reader thread join consume one absolute remaining reserve, bounded by both the session
and whole-command work deadlines plus the existing twenty seconds. A secondary
quit, kill, wait or stream-close failure cannot replace the first observation;
an otherwise successful session still fails if its cleanup fails. A live reader
thread's output stream is not closed across its potentially held buffer lock.

Portable controls use valid alternate recipes: all-white targets, swapped
red/blue, white inner BWSquare rectangles and identity affine. Stale
initialization must fail the edited color or full hot/cold comparison. The
scalar controls, source reconstruction and protocol subprocess tests are
distinct from actual Windows execution; they cannot supply a native pass.

## CI preflight boundary

The integration invocation and attempted evidence upload belong to the same
existing native job, after the Bunt reader build/provenance step. Evidence
identity includes the source revision and attempt. Missing evidence, failed
reader eligibility, malformed or unsupported execution, predicate failure
and upload failure must leave the selected job and existing `ci-verdict` red.
Bunt, Theta and Debris keep their own steps, artifacts and failure states.
Ordinary PR updates retain PR Build; the explicit Ready-for-review transition
requests integration on the current synthetic merge.

The caller and workflow require `groups.core` plus either the existing Theta
target or an exact changed input under `fixtures/graphs/channels15/`:
`neutral-colors.nwgraph`, `neutral-colors-edited.nwgraph`,
`bwsquare-producer-source.nwgraph`, `legacy-route-control.nwgraph`,
`source-spec.json`, `neutral-static-lit.nwgraph`,
`neutral-static-lit-edited.nwgraph`, `bwsquare-static-source.nwgraph`, or
`static-lit-spec.json`, plus `neutral-motion-lit.nwgraph`,
`bwsquare-motion-source.nwgraph`, `motion-lit-spec.json`,
`neutral-two-point.nwgraph`, `neutral-two-point-edited.nwgraph`,
`bwsquare-two-point-source.nwgraph` and `two-light-spec.json`. These inputs
select the native owner. The rule
preserves the shipping Theta input set and planner schema; unrelated fixtures,
documentation, and explicit historical profiles do not add these captures.
The two motion graphs and three source6 light graphs are explicitly
registered nonshipping reference sources in the planner. Their graph paths
and both spec paths appear in the caller's
`PROOF_INPUTS` and the existing workflow step's literal `if`; the spec uses
the existing core JSON routing. The exact selector test exercises each
isolated input, shared and mixed edits, unrelated inputs and historical
profiles.

Planned-source verification and pinned setup must succeed before the step can
start. `!cancelled()` permits use of an eligible reader after a later Bunt
diagnostic failure, while that earlier failure remains red. The step records
selected and attempted outputs before preparing its invocation. Its `always()`
upload runs only for selected, attempted work and treats missing evidence as an
error. Actual Windows/DXC execution and its exact run/attempt evidence remain
the pre-merge gate.
