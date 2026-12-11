# Colored channels15 native witness

Stage A of [support issue #180](https://github.com/Bateriusz/nodewerk/issues/180)
uses `tools/ci/channels15_native.py` and the existing Bunt/Theta
`nodewerk-studio-preview` presented-output reader. It adds no reader build,
player API, retained renderer, workflow, job or verdict format. The existing
`windows-native-proofs` job owns the execution and its normal completion
receipt. A caller failure remains a failure of that selected owner.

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

## Four captures in three sessions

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
`bwsquare-producer-source.nwgraph`, `legacy-route-control.nwgraph`, or
`source-spec.json`. These inputs already select the native owner. The rule
preserves the shipping Theta input set and planner schema; unrelated fixtures,
documentation, and explicit historical profiles do not add these captures.

Planned-source verification and pinned setup must succeed before the step can
start. `!cancelled()` permits use of an eligible reader after a later Bunt
diagnostic failure, while that earlier failure remains red. The step records
selected and attempted outputs before preparing its invocation. Its `always()`
upload runs only for selected, attempted work and treats missing evidence as an
error. Actual Windows/DXC execution and its exact run/attempt evidence remain
the pre-merge gate.
