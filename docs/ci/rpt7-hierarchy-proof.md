# Neutral RPT7 hierarchy native proof

## Linked RPT7 and Glare

A mixed whole film with RPT7 reserves the global Glare bank before any
linked child is opened for materialization. At standard film extents the
bank reserves eight roles and 40,200 UTF-8 bytes from the fixed shader
module and extent prefix. Actual lowering prepares and accepts the bank
once before appending its roles. Each selected SDF cue uses that same bank.
The ordered Glare program remains restricted to eligible SDF cues and
the existing compositor keeps its own reservation.

The final RPT7 receipt includes the complete program and section record
counts. The lowerer applies the selected NWP parameter section bound before
reporting completion. The linked-film 1.3 extension can raise the PARM
section bound. The raw cage limit, record caps, and other section limits
still apply. The existing cue-wire test exercises a mixed RPT7/Glare
package and its checksum-correct cue overlap refusal in both package readers.

The opt-in selector is
`tests/focused_windows_rpt7_hierarchy.py::test_rpt7_hierarchy_post_reload_native`.
It uses the existing `pr-focused-tests.yml` Windows focused route and the
ordinary Studio `PackagePlayer.readbackPresentedOutput` reader with validation
and WARP-only selection. Its implementation does not add a workflow, a player
variant, an automatic per-demo CI gate or a physical-device requirement.

The ordinary authoring overlay now retains validated, read-only raster parts
and cage uploads when all descriptors and parameters are unchanged. The old
texture-seed comparison could not identify these seven uploads. Resource 1,
retained recipes and texture seeds retain their original rules. Dirty resources,
INIT dispatch signatures and complete-bank checks still govern replay.
The 29 reused resources and 0 executed / 31 skipped INIT dispatches remain
native acceptance conditions. The received observation below satisfies this
neutral contract at its recorded source.

## Received observation on 2026-12-15

[Windows run 49565430712, attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/49565430712/job/152616217871)
passed on source `7e3eca396a69d49c7cc406b34ab650ec5db4ea2c`, tree
`9326d40942804ca10b94c1d7214e5e82fb42d088`, base
`af2e180cbdb9c71997dd54e19a8f1911b75c248b`. Original artifact
16893575085 is 1,964,881 bytes with SHA-256
`448b546769243883e9ede0f8aa6336b42198db8246f5caa3b84f1889fc084e38`.
Its 70-member payload index is
`a6e2372effb1e8eb46feb2988aaf44bca135f2578b5ecdf0749f46ac9a4f07c5`.

The ordinary WARP reader captured all four frames. B hot and cold outputs
match byte for byte and differ from A. All 29 resources and 32 roots were
reused; the reload executed zero and skipped 31 INIT dispatches without
device recreation. The original owner records confirm safe process and output
retirement. The independent Linux receiver decoded all three packages,
regenerated their source identities and checked all frame, allocation and
negative-control predicates. Its original result SHA-256 is
`e33da22ae98a160a4c00d07cd01787dbcc9664bd9f21ae2976aa566e6fa6231a`;
its four-member result seal is
`3a6f16b7635f6c1056409b46ed2046149485bdbc9724a8bae84b452ae13864df`.
[The coordinator reception record](https://github.com/Bateriusz/nodewerk/pull/288#issuecomment-7738925094)
binds the original attempt and separate Linux reception release. Linux performed
no shader compilation or native rendering. Prior failed attempts remain recorded
as failures; this observation does not establish full Candytron fidelity,
physical RTX acceptance or a later head's integration qualification.

## What the proof receives

Three editable neutral graphs call the existing `hierarchy_document()` and
`curve()` factory in `tests/test_nw06_raster_hierarchy.py`. The changes are the
approved 96x64/full3:2 output,32x64 post pool, quarter-x offsets−10/−2/6/14,
weight64, subtract1/2/3, gain340/255, smooth merge and two full-frame constant
add→multiply layers. Geometry, signed cage3 scale, hierarchy/TCB, camera clock,
five generated image owners, D/D/P lights and fourteen ordered draws remain
those of the existing factory. The three seed/layer choices are:

| Variant | Seed gain | Add codes | Multiply codes |
|---|---:|---|---|
| Off | 0 | 0,0,0 | 255,255,255 |
| A | 255 | 17,33,65 | 128,128,128 |
| B | 255 | 17,33,65 | 96,160,224 |

Three ordinary pinned-DXC1.8.2407.7/O2 `nodewerkc.py compile-package` calls
produce the packages. The proof receives the actual build reports and package
blobs. Per-role source/entry/target/DXIL hashes come from those reports and are
compared to the packages. Compiler options and first-unique relative filenames
are bound to the exact ordinary exporter source and recorded CLI. The receipt
does **not** claim it intercepted each DXC subprocess or retained its temporary
shader files. No old Candy production shader cache is imported.

Each package has 29 resources, 15 parameters, 32 roots, 63 shader roles,
217 INIT records and 113 FRAME records. The standalone package appends one
terminal `frame.present` for output resource 2 to the 112-record leaf body.
RPT7rev2 has a144-byte header and2128-byte
table, canonical aspect3:2, viewport0,0,96,64 and reduced sampling denominator
6×2=12. Its31 INIT dispatches have four bank, seven private argument and twenty
image/mip owners. Each frame has14 indirect draws followed by seed, quarter,
tint and output. The49 PSOs comprise35 compute and14 graphics. The71 root
binding declarations are recorded separately from actual descriptor allocation.

Before starting any reader, compare the off, A and B records, including typed
parameters, roots, resource descriptors, INIT, frame schedule, capabilities and
shader metadata. Only seed and output bytecode can differ for off versus A.
Only output bytecode can differ for A versus B. Graph-specific compiler and
derived profile fingerprints vary by design. Linux repeats these checks and
regenerates the source identities independently.

Native sequence: Off cold, A cold→B hot, B cold, all at source tick2400. This is
four rendered frames in three sessions. The default ordinary reader is
headless, so its DXGI `frames_presented` counter is expected to be zero: the
proof receives the presented-output buffer, not a window-display acceptance.
Each frame's statistics are copied before the next render/load overwrites
`stats.json`. Original stdout is retained and compared to events. Opcode
telemetry is bound to the actual package schedule to identify ordered shader
owners; it is not mislabelled as named shader telemetry.

Before the reader starts, A/B must have identical typed parameters, resources,
roots, initialization and frame records; only the final output specialization
may differ. The hot event and its per-frame statistics must show all29 resources
and32 roots reused, zero INIT dispatches executed and31 skipped, with unchanged
INIT dependencies. The stock authoring overlay conservatively recreates its14
graphics PSOs;34 compute PSOs are reused and the output compute PSO is recreated.
Cold INIT31/PSO49 are source schedule counts supported by successful ordinary
initialization, not an invented separate cold-dispatch telemetry field.

## Independent pixel checks

`rpt7_hierarchy_reference.py` uses integer/Fraction arithmetic and an independent
nearest-even IEEE754 encoder for the exact RGB8/255 lattice. It does not import
production post, quantization, normal-word or sampling functions to compute
expected pixels. Alpha must be exactly one; off-lattice values are rejected.

Pool centers align with off pixels `(3k+1,y)`. This recovers every seed Q8 code.
Quarter taps clamp at the edge and preserve both distinct half-up Q8 stores;
tint subtracts1/2/3 and multiplies by340/255. For observed off code m, the unknown
integral main numerator S is `[max(0,12m−6),min(3060,12m+5)]`. The reference
propagates both endpoints through smooth merge and the separate add/multiply
stores. Every received output channel must lie in its own inclusive integer
interval. Counts of singletons and ambiguous intervals are retained.

The first and last four off rows must be black. Their exact A codes are9/17/33,
and B codes6/21/57. The fixture also requires16 nonblack off pixels, four distinct
off colors, two distinct seed colors, a nonzero tinted branch and an observable
filter distinction after the late stores. The retained actual A image must
fail the B oracle. Scalar reordered-layer and omitted-multiply-store controls
must also fail. B hot and B cold must match bit for bit and differ from A.

These observations qualify typed execution, the post/output equations and
ordinary reload. They do not reconstruct an independent geometry image, prove
full Candy source fidelity, qualify physical RTX or measure device performance.

## Ownership and fixed envelopes

The whole capture driver runs as an existing `OwnedBuilds` child. Its ordinary
reader `Popen` therefore inherits the Windows Job. A single shared minimal
runtime/header/graph-helper predecessor is built first; reader, Graphics Tools
and the three exports then use `run_independent_owned` with measured CPU/RAM
and disjoint roots. A shared dependency family latches the first fault. No
following frame is queued until the current frame passes its checks.

At entry, authenticated focused-job elapsed time E gives private work
`min(480,980−E)` seconds; less than300 seconds rejects before setup. Retirement
finishes by job second1000. Runtime has90 seconds, parallel preparation240
while leaving150, serial captures120 (30/60/30), final seal30 and failure
retirement20. No phase resets the global deadline. The setup receipt's350-second
envelope is exactly90+240+20, not an additional allowance.

Memory admission uses the ordinary hosted allocator,2GiB per selected slot and
another2GiB host headroom. It is a scheduling reservation, not an enforced
Windows process RSS limit. The actual native package/allocation observations
must fit16MiB including aligned resources/uploads and256 descriptors. The
ordinary two-slot upload ring is 131072 bytes. Each package must fit the
64 KiB buffer upload stride. Two views per resource plus the output bound
headless descriptor use at 59. Each session passes the 16 MiB limit through
the ordinary Studio `--memory-budget` option, checked at initialization and
reload before rendering. Per-frame statistics retain the actual checks. Logical resources are
8507888+cage bytes, at most8519744. Each package is at most16MiB; SHDR at most8MiB,
each DXIL128KiB and decoded unique plus referenced blobs16MiB. The existing
source guard keeps512KiB per role and8MiB per leaf. Three exports have at most
189 role references/compile calls before ordinary per-export deduplication.

Private work is limited to4GiB at phase transitions, logs8MiB, retained regular
members64MiB and final evidence256MiB/4096 files. The four captures total393216
bytes. These are explicit transition/copy checks, not OS write quotas. Copying
requires confirmed process-tree and output retirement; unconfirmed trees retain
their private workspace for diagnosis. Received paths must be regular,
nonlinked and free of case aliases. Check both source and destination trees
for junctions and other reparse points before copying success or failure evidence.

## Separate Linux reception

Run `tools/ci/rpt7_hierarchy_native.py verify` with the original focused evidence,
focused receipt and explicit repository/run/attempt/source/base/ref/PR identity.
The current checkout must be the exact source. The existing `LinuxOwner` grants
one CPU,120 seconds work,20 seconds retirement and a1GiB address-space cap.
It verifies source/tool/build/header custody and decodes the three actual
packages. It regenerates each small neutral source program once, compares all
records, roles, source hashes and compiler fingerprint, and rechecks every
frame/statistic/negative. It does not build, execute the Windows helper, invoke
DXC, reconstruct the production pair/master or start a device.

The twelve portable tests cover document edits, independent rounding,
quarter stores, exhaustive small numerator bins, fixed-row/stale/store negatives,
fixture validity, budget refusals, package-bound frame statistics, cross-package
mutations, the Studio budget argument, junctions and fractional cutoffs. Only the
fixture-edit test intercepts the exact settings-template `load_graph` using the
existing record-only parser; that test performs no admission, bake or lowering.
Its success is not a native qualification. Hosted execution still requires the
approved exact source, CODE2 and applicable current CI/base gates.
