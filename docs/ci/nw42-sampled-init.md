# NW42 sampled INIT in the existing Debris native role

The [approved R2 design](https://github.com/Bateriusz/nodewerk/issues/189) and
[coordinator PROCEED](https://github.com/Bateriusz/nodewerk/issues/189#issuecomment-7613192223)
add one bounded functional witness for the reusable sampled INIT operators.
The owner remains `windows-native-proofs`, its `debris_clothing_observation`
step, the authenticated stock Bunt reader and the existing observation artifact.
The workflow, reader API and 12-minute owning step are unchanged.

## Work and deadlines

The original R3 scope keeps its four ordinary packages, four sessions, eight
captures, 207,454,208 raw bytes, pixel/source predicates and 300-second native
deadline. [`debris_sampled_init.py`](../../tools/ci/debris_sampled_init.py)
appends these ordinary sources from `fixtures/nw06/retained-sampled`:

| Source | Session | Output | Absolute ticks |
| --- | --- | --- | --- |
| `proposed-neutral.nwgraph` | neutral | 512×512 RGBA32F | 0, 1 |
| `proposed-source.nwgraph` | source | 512×512 RGBA32F | 0 |
| `proposed-source-edited.nwgraph` | edited | 512×512 RGBA32F | 0 |

The addition is exactly three sessions, four captures and 16,777,216 raw bytes.
Combined totals are seven sessions, twelve captures and 224,231,424 raw bytes.
Each source is compiled through ordinary package export before captures begin.
Preparation time and per-package compilation time remain separate measured
fields; the owning 720-second step includes this work.

The sampled native segment has its own 240-second deadline, starting before
input authentication. Its limits are setup 20 seconds, each startup 30 seconds,
each render/readback/comparison 10 seconds, and each shutdown 10 seconds.
The existing session helper reserves 15 seconds for cleanup and allows at most
5 seconds for graceful quit within shutdown. Evidence writes are included in
the segment deadline. The original R3 budget remains separate. These bounds
are functional limits, not performance estimates. An observed overrun remains
a failure and does not authorize extending the owning step.

The existing 5000 ms frame/copy fences remain in force. Calls pass the explicit
512-square extent and `--validation`; no offline-wait override is supplied.
The first failed source check, startup, readback, pixel comparison or shutdown
stops later sessions. Original pending bytes, events, statistics and stderr
remain available. Cleanup and evidence errors cannot replace the first error.

## Exact source and compiled roles

The caller authenticates current revision/tree, its selected product plan,
workflow run/attempt, the existing reader receipt and provenance, and pinned
DXC bytes. Both fixture directories and the new helper are tracked inputs.
The three graph files and the 9,352-byte `sampled-controls.json` retain their
reviewed R2 hashes. Controls are read as fixed data; the comparator never runs
the reference generator to produce a new expected image.

Each source is independently reopened, optimized and lowered through the
ordinary engine. The checker rebuilds the complete source-selected package
from its actual compiled shader records and compares resources, parameters,
roots, INIT, FRAME, capability fingerprint and shader metadata. One retained
v4 bank is required. Neutral has 62 resources, 21 roots, 106 shader roles and
32,732,372 logical resource bytes. Source and edited each have 61 resources,
21 roots, 103 roles and 32,741,728 logical resource bytes.

Before native work, the existing Windows source replay independently compiles
each unique source-generated HLSL role with the pinned compiler. Its exact
DXIL bytes must equal the package bytes. The existing raster verifier checks
container structure, entry, stage, thread group and closed v4 family, and
authenticates the disassembled compiler identity. Shared identical source
roles must have identical bytes. This is a local verification reuse and does
not promise a cross-package compiler cache. Input hashes, source reconstruction
and compiled role inventory are checked again inside native setup.

## Frozen predicates and result meaning

Every channel is finite, in `[0,1]`, and within `2^-23` of a UNORM8 value;
whole-frame alpha recovers 255. Neutral uses eight frozen 4×4 color ROIs with
RGB8 tolerance 2, including coplanar and occluded patches. Its tick 1 raw image
must be byte-identical to tick 0. Source and edited use eight frozen points
with RGB8 tolerance 4 and the unchanged underlay ROI with tolerance 2.
The source edit must change at least 120,000 pixels by more than four RGB8
levels in some channel and have a maximum channel change of at least 50.

The six independently frozen wrong-material controls are MUL1, EQUAL, strict
LESS, ALWAYS, depth writing and wrap addressing. Portable tests reject these,
stale edits, insufficient image change, zero/NaN/alpha/extent failures and
sub-UNORM raw changes on the exact repeat. Real protocol-only child processes
exercise deadlines and first-failure custody. Those tests are comparator and
process evidence; they do not supply native or GPU pixels.

The root receipt retains the original R3 counters and adds `r3_status`.
The distinct `sampled_init` section owns new source/package identities,
compiled role replay, sessions, captures, limits, elapsed times, status and
first failure. Successful execution adds explicit combined totals. The command
passes only if both segments pass. The new source and edited observations use
fresh processes and prove changed INIT output, not native hot reload.

## Routing and scope

The new graph and control paths are nonshipping `reference_sources`. They do
not become a production master or delivered sample. The existing NW06 test
family owns portable checks. A narrow `DEBRIS_NATIVE_INPUTS` selector ensures
that each new fixture/control, the new helper and the existing clothing caller
select core, portable contracts and the actual Debris native owner. Tests use
the real planner and current workflow predicate, preserve shared/mixed scopes,
exclude docs-only and unrelated samples, and reject failed or missing
prerequisites. Current release/helper closures include both retained v3 and
v4 readers; historical manifest bytes remain unchanged.

This bounded witness does not promote the full Debris production, establish
original material tie ordering or whole-demo fidelity, satisfy physical GPU
performance claims, or close NW42. Those obligations retain their separate
owners and evidence.
