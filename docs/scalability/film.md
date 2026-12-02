# Production film: immutable instances and traversal

The existing `production-v1` graph selects one time-varying film specialization
and a versioned initialization parameter (`film_scene_v1`). Ordinary graph export
and the stateful sample/History assembler preserve the same parameter and give
it its own SRV. Compact NWP preserves canonical bytes; the native upload binds
it once before frame execution. The standalone player does not compile shaders.
Historical verification and inspection keep their original proof scopes.

The NFS1 buffer has checked little-endian 32-bit offsets. It stores fixed-stride
instance, unique solid/material, preorder BVH and key records, not HLSL for every
instance. Object ID is stable author order. A miss skips an entire subtree;
a hit evaluates only the candidate's real bounded solid. Equal distance resolves
to the lower ID, including for DXR candidates returned in implementation order.
Normals are evaluated for the selected non-shadow hit. Static parent runs compose
into a reusable inverse; animated channels use binary search over deduplicated
key spans on the authoritative action tick. No per-lane or per-group array grows
with total objects. The optional TLAS has its own root SRV; it is not a substitute
for the immutable scene SRV or the compositor's predecessor/current SRVs.

`rendering.resource_budget` can set `max_surface_bytes`, `max_scene_bytes`,
`max_pixel_iterations` and `max_dispatch_samples`. Defaults are 64 MiB (the NWP
single-buffer cap), 8 MiB (PARM blob cap), 4 Mi bounded field/loop iterations
per shaded pixel and 64 Mi shaded samples/dispatch sequence. The latter two are
configurable watchdog policies, not measured GPU instructions or a promise of
real-time speed. A conservative spatial cohort bounds which solid boxes may
coexist along *any* finite ray of the selected length; large boxes always count.
The historical 225-billion estimate is reported as `historical_whole_frame_units`
for comparison only. Overlapping/co-located geometry still costs real work.
For every candidate and the final hit, admission charges a static run as one
matrix lookup or an animated frame as one parent step plus keyed-channel
endpoint tests and a conservative binary search. These costs accumulate over
all dynamic ancestors; a 64-deep chain of 17-key channels accounts for 2,080
total ancestor frames rather than the 64 frames of unrelated roots. Camera
and spatially eligible light/window lookups are charged separately.
SM6 group's 32 KiB shared-memory constraint and actual buffer extents are checked
independently of selected policy. No automatic quality or resolution fallback.

Portable observation, matched settings: 2560×1440, 2 samples, 2 reflection
bounces, 160 steps, radius 3 bloom, same sphere definitions/lights/paths.
Single Linux host runs with real DXC 1.8.2407 (-O2), indicative and not GPU timing:

| Authored objects | Table bytes | HLSL bytes | Common / inline DXIL bytes | Common / inline compile, s |
|---:|---:|---:|---:|---:|
|33|7,128|25,183|37,160 / 36,908|0.364 / 0.326|
|65|13,656|25,183|37,160 / 36,908|0.253 / 0.283|
|1,024|209,292|25,185|37,160 / 36,908|0.258 / 0.318|

The two extra source bytes encode the longer decimal literal; instance growth
did not grow either compiled shader in this probe. Python and independent C++
decoded/re-encoded the 65-instance 1440p History package byte-identically.
The bounds/curve tests compare against an independent exhaustive walk and the
shared CPU solid oracle. Native readback, WARP and matched Ada are separate gates.
Group-level particle processing and standalone geometry admission are not certified
by this scene checkpoint.

## Geometry composition

Production validates and counts the child-before-parent definition DAG in
`geometry_dag.py`; repeated references don't duplicate authored allocations.
An independently selected geometry policy can bound definitions, ancestry,
theoretical primitives/instances, executable field work, and estimated memory.
Legacy proof profiles keep their historical policies. Monotone, axis-symmetric
sphere/box fields on a finite translated Cartesian lattice need only the nearest
clamped cell: their distance is monotone in each absolute local coordinate,
including the interior of a box. General offset/deformed shapes still evaluate
each translated instance and are charged accordingly. A lattice count per axis
must remain exactly representable in single-precision shader coordinates
(2²⁴); malformed/wrapped dimensions and overflowing counts cannot bypass costs.
A 700×701 lattice shared by two paths represents 981,400 primitive occurrences
using 603 definitions including a depth-600 composition. The boundary, centre,
cycle, explicit memory exhaustion and deep logical-parent controls run portably.

### Shared effects, lighting, shots and History

Production may author ordered `particles.emitters` and `flashes`. A legacy
singular emitter/flash remains valid. An emitter's optional
`active_cue: {cue, duration_ticks}` is on the presentation clock, whereas the
seed velocity, sampled moving origin and closed-form particle age use action
time. Overlapping cues union per light/lane with half-open intervals. Point
lights support position tracks. The shared typed GPU buffer stores tracks,
lights, camera shots, emitter/velocity records and activation intervals. Both
History shaders read the same camera data at the current and predecessor ticks,
including transitions. No camera- or light-specific shader source is generated.
The CPU/GPU buffer contract is explicitly R32_UINT, not a raw SRV.

One 8×8 group projects an emitter in 64-sprite slices, spatially admits only
overlapping discs for that tile, and folds coverage without overflowing/drop
semantics. Worst-case projections, candidate coverage tests, cue-overlap peak,
and actual shared tile/halo bytes are reported separately. Configurable
`max_particle_projections`, `max_particle_coverage_tests` and
`max_acceleration_bytes` are admission policies, not GPU timing promises. AS
allocation is checked using device prebuild requirements and committed sizes.
Standalone historical ParticleHistory rejects oversized initial storage before
constructing a particle. A 65-object case with 12 camera shots, 14 lights,
four independently tracked flash/particle lanes and 726 simultaneous sprites
uses a 27,048-byte immutable scene and 4,948 bytes groupshared. At 96×64 with
two scene samples per frame: at most 139,392 projections, 27,320,832 coverage
tests, with no per-lane total-sized arrays. Linux DXC 1.8.2407 compiled the
same workload as Common CS6 (49,036 bytes), optional CS6.5 (47,464 bytes)
and History feedback (14,084 bytes). No physical execution or FPS implied.

### NFS1 table layout (revision 1 of the production contract)

Little-endian, 4-byte aligned; serialized as one `film_scene_v1` PARM and a
typed `R32_UINT` GPU resource. The 120-byte header starts with magic/version,
object/field/material/object-BVH/key counts, then those five byte offsets.
The remaining nine offset/count pairs describe light, emitter, seed velocity,
cue window, shot, lighting BVH, History-reset, emitter activity and active ID records, in that order.
Strides respectively: 140/28/36/32/20/48/100/12/8/84/32/4/12/4 bytes. No native
pointers, per-instance descriptors or implementation-dependent struct packing.
A validated logical parent and independently terminating compressed ancestor
path are retained. BVHs have complete binary preorder, forward escape indices
and unique leaves. Tracks preserve monotone ticks and reference checked spans;
the reader validates every float and finite field bound, both trees, every
control/window span and ordered reset cuts before GPU upload. In the production
History command schedule the sample reads the table at t0; the composition
reads the same table at t0, current typed pixels at t1, previous at t2.
Previous formats without NFS1 retain their original bindings.

The effects measurements above describe the first camera/effects checkpoint;
the integrated version adds swept emitter spheres, lighting BVH and indexed
History resets. Their bytes are included in `scene_table_bytes`. Long light
runs outside a shaded point now skip complete subtrees; widely separated
instances are additionally bounded by maximum per-axis interval overlap.

The normal tile shader resolves sparse emitters by binary-searching the presentation
tick, then visiting only active IDs in authored order. Persistent or dense patterns
can be cheaper as a direct lane scan. Before allocating the expanded index the
compiler counts its bytes, compares the worst per-tile lookups and selects an
admissible mode; both paths report and bound their actual schedule test envelope
using `max_emitter_schedule_tests`. Freeze/reverse affects trajectories, not the
monotonic presentation clock driving cue windows.

Camera admission charges both pose tracks on each side of an authored transition.
The sampled History compose pass independently prices the current and predecessor
camera lookups and the sorted reset-boundary lookup. Both native and Python NFS1
readers independently reconcile the optional activity index with per-emitter
half-open windows at every change tick, including tick zero and the final expiry.


## Physical regression follow-up: resource-planned group preparation

The owner-operated Ada baseline/candidate/baseline run of the six-second
Hotel Corridor reference on 2026-11-30 (driver 610.88, native 1920x1080)
recorded 362/249/360 actual render samples excluding six ETW guards,
with PresentMon median GPU Busy approximately 13.06/16.50/12.98 ms.
This is a material regression of the original NW-15A runtime checkpoint;
it is not a measurement of the following fix.

The production compiler now plans optional group-local caches for resolved
object frames, conservative BVH records, camera and tiny light lists, using
an 8 KiB occupancy-oriented shared working-set target and the actual tile
storage. The 32 KiB SM6 limit still governs admission. An expensive eager
hierarchy setup or a working set that does not fit selects streamed NFS1,
not rejection, truncation or lower quality. The existing per-ray admission
envelope is retained conservatively and eager group preparation is reported
separately. Field identity is fetched once with the object frame, not inside
the SDF or normal-sampling loop. Direct traversal of up to two lights is
an execution strategy only; all larger light sets use the spatial tree.
History shares camera/reset state across each group, including padded edge
lanes. Particle chunks use remaining shared storage to reduce barriers;
all particles still contribute in authored emitter order.

NFS1, package ABI, authored productions, resolution, ray steps, samples and
audio are unchanged. Historical proof shader source is retained. The
optimization does not claim per-frame global preparation: the large-scene
streamed path still reconstructs candidate transforms; frame-wide prepared
resources/refit, per-frame particle projection/binning, and stage timestamp
profiling remain candidates for subsequent work within NW-15A if needed.
The new code requires fresh Common/DXR compiler and readback results and a
matched Ada baseline/new/baseline physical benchmark before acceptance.


### Global frame preparation (NW-15A, stage III)

Production film exports schedule a single `FilmPrepare` compute dispatch before their raster work. The immutable NFS1 scene remains the source of truth. A separate raw UAV (`film_prepared`, u1) holds resolved camera/action/reset state, object inverse transforms/local bounds/field identifiers and evaluated lights. Each state takes 64 + 96*N + 32*L bytes for N instances and L lights. Dispatch dimensions are ceil(max(1,N,L)/64) by 1 by the number of states (1 for stateless films, 2 for sampled History). The latter holds both the requested presentation tick and the exact 120 Hz predecessor; no previous frame's buffer contents are required. The History compositor consumes the two prepared cameras and reset decision, including on seeks, cuts and tick zero.

The existing frame command ABI supplies UAV barriers before preparation and before consumers. Python and C++ package validators check size, shape, preparation ordering and descriptor bindings. No new NWP opcode, NFS1 revision or quality setting is introduced; the binding/schedule extension requires the matching player. Small scenes retain the optional group-local cache of prepared records, while large scenes read the same global records without the shared-memory array. Transform reconstruction happens once per object per prepared state, not once per tile/ray. The static swept BVH and existing particle projection/coverage paths remain in place. The former traversal work envelope is retained conservatively pending physical profiling; no performance claim follows from the initialization-count reduction alone.


### Tick-local object BVH refit (NW-15A, stage IV)

Global Frame Preparation is the production architecture, not an experiment. Its stage III fixed-tick Ada comparison against stage II reduced GPU time in all 12 tested points. The existing NFS1 authored median-split preorder BVH now supplies topology and swept fallback bounds. FilmPrepare dispatches over preorder slots (only leaves evaluate their transform), and writes one current leaf per object plus an object-to-leaf map. FilmRefit runs one independent workgroup per subtree, with 64 lanes reducing the prepared leaf bounds to a new internal bound. It reads no internal outputs of the same dispatch, uses no cross-group synchronization or spin wait, and retains exact authored leaf IDs/skip links. The generated median split is validated for the refit path; total work is O(N log N), not a claim of work-optimal O(N) refit. Admission reports actual subtree visits and group-reduction work. The group grid is two dimensional when the number of branches exceeds the D3D12 dispatch-X bound. No authored object-count cap is introduced.

Each prepared state now contains 64 + 96*N + 32*L + 32*(2*N-1) + align16(4*N) bytes. Current and sampled predecessor slices are still independent and rebuilt on every requested tick. Two additional commands (refit dispatch and UAV barrier) order the dependent reads. Both package validators bind the refit shader, resource size, exact grid and barrier sequence; earlier prepared-state packages retain their original layout/schedule. NFS1 and NWP wire versions remain unchanged.

World-static objects retain their original fixed bound; descendants of animated parents are not treated as static. A two-leaf subtree uses a single-lane reduction without group barriers. Moving leaf bounds are computed from the actual float inverse used by ray marching, with an explicit inverse residual enclosure and conservative roundoff padding. Unstable conditioning, nonfinite/disjoint results, very large numerical envelopes or unusual rays use the former swept bounds; there is no dropped object or new authoring limit. The reduced bounds are intersected with the original swept leaf and the hierarchy is recomputed from those leaves. Common traverses the refitted hierarchy; DXR keeps the original hardware acceleration structure (no BLAS/TLAS rebuild/update), but checks the same prepared leaf before evaluating the solid. Light BVH and particle scheduling are unchanged. Stage IV requires native readback/CI and separate Ada profiling before acceptance.


### Global particle projection and factorized screen bins (NW-15A, stage V)

Dynamic BVH Refit and global Frame Preparation are the production architecture. Stage IV's matched Ada fixed-tick comparison with stage III reduced the median GPU duration at all twelve measured points. No geometry, light, History or quality semantics are changed by the particle pass.

When the NFS1 scene has particle velocities, the schedule adds FilmParticles after FilmRefit and a UAV barrier before either raster sample. The dispatch is ceil(V/64) by 1 by the number of prepared states, where V is the number of authored velocity records. Each lane locates its emitter in the contiguous ordered velocity partition, checks the existing half-open activity window against the prepared presentation tick and projects its active particle using the same action tick, camera, age, origin curve, velocity, gravity, drag and radius as the former tile code. Inactive slots do not evaluate trajectories. Current and sampled predecessor states remain independent, including at a cut or seek. The empty-particle graph has no additional dispatch.

Each prepared state appends 16*V bytes of projected float4 discs and 512*ceil(V/64) bytes of screen bin masks. Each 64-ID block has 32 X and 32 Y bins, represented by two uint masks per bin. Projection lanes publish packed inclusive ranges with an adjacent-bin roundoff guard; a deterministic gather owns each mask word and constructs it without atomics. The complete mask is overwritten on every dispatch, including empty and partial blocks. Tiles intersect the unions of the X and Y masks for their actual padded region, mask out IDs belonging to other emitters, then apply the established exact tile, depth and coverage tests. Compositing remains in authored emitter order with a maximum per-emitter coverage. There is no bounded list of bin members, global append overflow, particle drop, or quality reduction. The 64-ID block and 32-bin axis are indexing granularities, not authored-scene caps. The former emitter-level swept rejection is retained.

Admission checks actual prepared-buffer and dispatch dimensions, reports active projection work (rather than tile count times active particles), authored eligibility work, bin membership tests, mask reads and the unchanged conservative upper bound for coverage. GPU scratch for each projection group is 512 bytes of packed ranges. Raster lanes own disjoint tile/coverage slots, read projected discs directly via the set bits, and rendezvous only once after the particle pass before bloom. There are no atomic append counters or barriers inside data-dependent particle loops. Python and C++ independently validate the contiguous velocity ownership, size, shader ID, exact grid and UAV ordering. Existing packages without FilmParticles retain their older prepared-state layout. No NFS1/NWP version or opcode changes. Native pixel-oracle coverage includes moving geometry, overlapping differently tinted particles spanning blocks, cue gating, the last partial block, a depth-rejected sprite and tile boundaries. The small reference and bin tests cover bloom halos without increasing the expensive full-raster WARP proof's ray-sample count. Physical performance and complete playback still require validation.


### Accepted stage V physical checkpoint

The owner selected Global Frame Preparation, Dynamic BVH Refit and Global
Particle Projection & Binning as the production architecture after matched
fixed-tick profiling. All three are retained independently of subsequent
raster optimization experiments.

Stage V head `fa9d9caa66eeddcd1dc8365864df3812d2d23b9e`, tested revision
`3ffbd559a3aa994921eca473016d0c1fc484091a`, tree
`86838f5d89d37a8b8d61489abd55274fcfaa0922`.
[Green hosted CI](https://github.com/Bateriusz/nodewerk/actions/runs/46413548883)
includes the independent native 1440p readback; the prior access violation
did not recur. [Immutable Windows artifact](https://github.com/Bateriusz/nodewerk/actions/runs/46413548883/artifacts/15376780573),
archive SHA-256 `b78b3963794cbffc3736000f031fad7f68be3fb6f1d5d91118cef689dcad9d88`.
Owner's profiling ZIP SHA-256
`9f1a6c074f9c09d7f10b11459896fb161e118c8f3b235df65c9b02b311c569ee`.
RTX 4060 Ti, NVIDIA driver 610.88, Common, 1920x1080, borderless fixed-tick
synchronous GPU timestamp profiling. All twelve points completed with twelve
frames/Present calls each and window activation recorded, for 144 frames and
1,296 timestamp intervals. Drop the first repeat per point, take per-point
medians, then their arithmetic mean. Verified recorded build revision/tree
and packaged NWP/link-manifest hashes against the evidence. The executable
is not part of this evidence ZIP; its hash was checked by the owner script
before launch.

| Production | Fixed presentation ticks | GPU frame ms | FilmPrepare µs | FilmRefit µs | FilmParticles µs | Main raster ms | History sample ms |
|---|---|---:|---:|---:|---:|---:|---:|
| Hotel Corridor | 24000,72000,120000,168000,216000,264000 | 10.322261 | 11.264 | 2.048 | 4.096 | 4.626432 | 4.628992 |
| Latchkey Protocol | 626400,1304648,2668328 | 6.125227 | 13.995 | 2.048 | 5.120 | 5.993813 | — |
| Umbra Relay | 480000,1506248,2131208 | 1.765376 | 15.019 | 2.048 | 5.120 | 1.632256 | — |

The frame intervals are synchronous diagnostic GPU durations, not measured
display pacing or continuous audio playback. They are the reference for
stage VI; further full NW-15A qualification and actual large-production
capacity studies remain open.

### Stage VI candidate: field-specialized ray marching

The production path used to call a dynamic field switch on every distance
sample. The field ID is invariant within a candidate march. Generate one
shared scalar field entry and one bounded specialized marching case per
unique object-bound geometry root, not per instance. The scalar march
dispatcher selects that case once per candidate and the loop directly calls
its shared field entry. Normal sampling uses that same entry, through its
own dispatcher. The qualification shaders remain unchanged. Both Common
and DXR call the same production traceObject; their acceleration structures,
traversal order, tie policy, local intervals, maximum steps, epsilon,
step scale, stagnation and reflection/shadow semantics are unchanged.
A negative local-distance sentinel denotes a miss; the input interval is
nonnegative, and an accepted hit reconstructs its local point with the same
expression as before.

No wire/layout/dispatch changes, added caps or quality adjustments. The
existing conservative resource envelope is retained. The candidate removes
repeated field selection from the source-level marching loop; it does not
claim a measured speedup. Divergent field cases, compiled shader size,
register pressure and instruction cache effects are possible tradeoffs.
Actual pinned DXC, native independent readback and repeat matched Ada
profiling against stage V are required before adopting this specialization.


### Accepted stage VI physical checkpoint

Owner accepted Field-Specialized Ray Marching as the fourth production
architecture element, alongside Global Frame Preparation, Dynamic BVH
Refit and Global Particle Projection & Binning. Stage VI head
`5f5cceb4a047c9fc72d279fa05417d1fc6077ed9`, tested revision
`444ed72a9b874f732b4daf949b19e8d8206bc946`, tree
`9ec0af34cede167a01a4f03d5f8ef81f562d1d8d`.
[Green hosted CI](https://github.com/Bateriusz/nodewerk/actions/runs/46420566471)
and [immutable Windows artifact](https://github.com/Bateriusz/nodewerk/actions/runs/46420566471/artifacts/15379802262),
archive SHA-256 `ec692f4466d088f2947d7e2e7c969837eb7370113f121173f6b95456c741f526`.
Owner's stage-VI profiling ZIP SHA-256
`516e481c80508eaa23a94af769cd3c2d0364117bf10cf0a85bf51bd760d0b5d5`.
Rechecked both V and VI archives: same source/compiled score identities,
package and link-manifest hashes match recorded builds, RTX 4060 Ti/610.88,
borderless native 1920x1080 Common, 12 points, 144 frames and 1296
intervals per stage, window activation recorded at every point. Discard
the first repeat, average the per-point medians.

| Production | Stage V GPU ms | Stage VI GPU ms | Stage VI main raster ms | Stage VI History sample ms |
|---|---:|---:|---:|---:|
| Hotel Corridor | 10.322261 | 9.763157 | 4.349099 | 4.350293 |
| Latchkey Protocol | 6.125227 | 5.936469 | 5.805056 | — |
| Umbra Relay | 1.765376 | 1.748651 | 1.616213 | — |

All 12 median intervals improved; the small Umbra difference is within
potential measurement variation. Not a continuous playback qualification,
a physical DXR benchmark or a measured occupancy/large-unique-field claim.

### Stage VII candidate: exact-tick History sample reuse

The validated sampled-scene schedule already owns persistent producer
(current raw RGB+positive view depth) and predecessor buffers. After the
ordinary frame completes, the producer retains the uncomposited sample
for that exact presentation tick, and the predecessor retains the sample
for max(0,floor(clamped_tick/400)-1)*400. Reuse an equal predecessor
directly, or promote an equal producer to the predecessor via the existing
copy. Otherwise execute the original sample dispatch and copy. Previous
wins if both match. Neither the displayed/composited image nor a nearby
tick is a valid substitute. Both persistent resource placements must be
unique and outside alias activation; only the validated prepared film
schedule is eligible. Recursive and legacy qualification History remain
unchanged. No shader/format/command ABI changes or extra GPU allocation.
The single direct queue orders buffer transitions across submissions; tags
publish only after successful frame execution and retirement signaling,
and are invalidated during recording, on failure, resize, or resource
release/initialization. Cut/reset eligibility and exact reprojected depth
tests still run in the ordinary feedback shader on every frame. Reusing
an exact raw sample does not bypass a cut, seek or reverse rule.

The existing `--gpu-stage-profile --tick T --frames N` diagnostic retains
its full-render workload (no sample reuse), so its historical comparisons
are not inflated by repeated identical ticks. To measure cache behavior
explicitly, use `--gpu-stage-profile --gpu-stage-tick T1 --gpu-stage-tick T2 ...`;
`--gpu-stage-cold-history` on that same sequence disables reuse for a
matched diagnostic baseline. No implicit cache-disable for normal
playback. Query spans distinguish `history_sample`,
`history_reuse_previous`, `history_reuse_current` and actual
`history_copy`; new sequence admission checks the requested tick list,
ordered intervals, and invariant non-History stage identities. Native
CI must compare cached and cold final images byte-for-byte across
promotion, retained predecessor, cut, seek, zero-boundary and authored
freeze/resume/reverse/forward sequences on the small ordinary exported
scene with an independent, visibly blended flash/depth control. Every
non-History stage is checked against the exact package frame plan.
Existing 1440p native correctness remains required.

At typical 60 Hz a 120 Hz predecessor often falls between presented
samples, so hits are not guaranteed and may be rare. Same-tick repeats,
120 Hz aligned presentation and explicit tick sequences are cache
behavior controls, not evidence of ordinary 60 Hz playback savings.
Measure actual hit rates and costs over changing ticks and continuous
playback; the current stage remains a candidate pending CI and Ada.


### Accepted stage VII physical checkpoint

Owner accepted Exact-Tick History Sample Reuse as the fifth architectural
element, alongside the four previously accepted mechanisms. Head
`3f6ae19aec31dfde04e1509bccc9f018820fc52c`, tested merge
`24f048c5d191e2513258260431791b7f47ba32a4`, tree
`628748939645ab1b2782a00ba7c796abcf46ea9f`.
[Green hosted CI](https://github.com/Bateriusz/nodewerk/actions/runs/46426539009)
and [Windows artifact](https://github.com/Bateriusz/nodewerk/actions/runs/46426539009/artifacts/15382472967),
archive SHA-256 `7c81cc53f6091de882220396dae55117dda2dc572db0b129b8ad45c410a9a791`.
Owner's profiling ZIP SHA-256 (75 Hz display, owner confirmed)
`c3755e6535ac318d2861d2f83c6b0028c2940d064b9df1202703f2f2d57aba16`;
60 Hz repeat ZIP SHA-256
`3182c2a720a1be3d965aafc634e326e87b419edcaae5bd741e90c1ed839c5114`.
Recomputed from raw GPU spans. All three stage VI/VII NWP packages are
byte-identical. Fixed-tick cold diagnostic: discard first repeat, average
the per-point medians over the same 12 points.

| Production | VI at 60 Hz ms | VII at 75 Hz ms | VII at 60 Hz ms |
|---|---:|---:|---:|
| Hotel Corridor | 9.763157 | 10.590549 | 9.763328 |
| Latchkey Protocol | 5.936469 | 6.853973 | 5.940565 |
| Umbra Relay | 1.748651 | 2.153813 | 1.747968 |

The owner returned to 60 Hz without changing code; no material fixed-tick
regression remains at the matched setting. The two display modes were not
tested in a randomized causal experiment; GPU clocks sampled only before
and after the repeat do not establish the mechanism of the 75 Hz difference.

Variable-tick sequences in the first VII archive: 720 total diagnostic frames
(144 fixed and 576 variable), 7626 intervals, all 24 paired final image
hashes equal. Across six 12-frame sequences per cadence the reuse arm has
0/72, 6/72, 66/72 and 30/72 exact hits respectively for 60, 74, 120 Hz
and irregular synthetic spacing. Compare arithmetic means of frame spans
after dropping the initial frame of each run, not medians across a mixture
of hits and misses.

| Sequence | Cold ms | Reuse ms |
|---|---:|---:|
| 60 Hz | 10.909121 | 10.871668 |
| 74 Hz | 10.835037 | 10.417819 |
| 120 Hz | 10.847170 | 6.186031 |
| Irregular | 10.855176 | 8.688081 |

A measured benefit under the supplied tick sequence is not an ordinary
playback hit rate, sustained displayed FPS or physical audio qualification.
The 60 Hz repeat comprises 144 frames and 1296 timestamp intervals.
Normal rendering retains exact History semantics. No further raster
optimization is required for this checkpoint; the final NW-15A growth and
continuous playback gates remain separate.


### Stable nearest-hit selection (NW-15A correctness correction)

The [Astra P1](https://github.com/Bateriusz/nodewerk/pull/60#issuecomment-7293197406)
and [Sol P2](https://github.com/Bateriusz/nodewerk/pull/60#issuecomment-7293199969)
reviews independently reproduced traversal-order-dependent hits. The old
local clipping endpoint was obtained from the current best world distance
by a rounded multiplication and one next-float step. An exclusive local
loop could reject a representable equal-distance candidate before the
stable authored-index comparison; a zero-distance margin was also
subnormal. Reordering the CPU candidates reproduced the observed Umbra
radiator color within 1.84e-6 and closely matched two separate
Common/DXR divergence pixels. Those experiments do not establish the
cause of every differing pixel or the intermittent historical DXR failure.

The production contract now freezes the absolute ray segment before either
traversal. The existing swept/refitted BVHs, preparation, cached frames,
field specialization, scalar evaluators and any-hit shadow early exit
remain. Common branch filtering and DXR refit leaf filtering use the same
fixed ray segment. Each candidate intersects its own closed local slab
interval, checks the exclusive absolute ray end in world distance, and
marches independently of any previous hit. Selection is the exact minimum
of (computed world distance, authored object index); no epsilon tie band,
one-ULP extension, fixed ordering buffer, extra ray samples or new quality
limit is introduced. The independent CPU reference makes its previously
implicit authored-index key explicit. The qualification shader remains
unchanged.

This intentionally removes winner-dependent distance pruning, not spatial
BVH culling or field specialization. It can cost more on overlapping or
deeply layered surfaces; measure the corrected physical workload before
making any performance claim. If a faster cutoff is later introduced,
it must conservatively preserve the same independent candidate result and
exact total-order key, including both ends and zero/FTZ cases.

Required portable regressions exercise the real independent CPU renderer
with reversed and BVH preorder on the Umbra radiator, coincident surfaces
with distinct materials, a positive binary32 mixed-scale witness and
zero-distance FTZ. The existing native readback job additionally exports
one small headless diagnostic proof using the actual generated traceObject
and specialized field functions, testing both candidate orders, zero and
positive mixed-scale ties, a closer higher ID, a closed slab endpoint,
an exclusive ray endpoint and its adjacent lower float. It records
isolated-candidate validity/equality and selected material as well as ID
and distance. Its synthetic local slab subintervals are exact boundary
controls, not an ordinary production image or an Ada performance result.
Real Common/DXR physical Umbra agreement and independent qualification
remain mandatory; neither the correction nor an isolated regression proves
all previous discrepancies resolved.

### Inline DXR acceleration-structure sizing

The original independent 48×27 captures in [Windows CI](https://github.com/Bateriusz/nodewerk/actions/runs/46682276083/job/142766725709)
at tick 148800 differed despite identical DXR executables, packages and
manifests. Common, DXR B and all twenty diagnostic replays agreed; the
first DXR A remained a failure. Omitting only the authored
`corridor_left_wall` from the independent CPU oracle reproduced the
267-pixel count, bounding box and aggregate RGBA RMSE (0.06937866
vs 0.06937867 on the hosted capture), and matched all 48 retained RGB
values to within 9e-8. This identifies the missing wall contribution,
not the reason it went missing.

The inline runtime now uploads the instance before querying TLAS prebuild
sizes, so sizing and recording use the same nonnull instance address and
build inputs, as required by the [DXR sizing contract](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html#getraytracingaccelerationstructureprebuildinfo).
The BLAS/TLAS barriers, ray queries and byte-exact capture gate are
unchanged. If the discrepancy recurs, retain the original capture pair
and inspect per-ray DXR candidates and field hits before changing rendering
or acceptance; a later matching capture never overrides the original.
The failure-only `film-failure-diagnostics` artifact carries a separate,
immutable `determinism-original-captures.json` per mismatching pair before
any existing diagnostic replays. It gives the exact tick and raster plus
base64-encoded little-endian RGBA32F bytes, decoded size and SHA-256 for each
original arm. The two decoded images are capped at 256 KiB combined so large
renders still get the normal diagnostic comparison but are not attached.
Decode each `captures.a.data` or `captures.b.data` and check its `sha256`
against the independent smoke report before any analysis. This does not add
a GPU command, instrument the original shader, or allow a later pass to
override the first failure.

## Review corrections: representable inputs and bounded bin work

Both package validators require the immutable NFS1 scene resource 6 to be
R32_UINT, not just a buffer of the same byte size. Repeat spacing uses the
published positive 1e-6–1e6 domain on every axis. Production regular primitive
lattices round the signed clamped cell coordinate by splitting integral and
fractional parts, avoiding a large positive index bias in binary32. The
legacy proof lowering is unchanged. Global particle binning charges every
authored slot's eligibility and writes plus the gather tests and writes of
every dispatched 64-slot block (including all-inactive blocks). The independent
`max_particle_binning_tests` default is 512 Mi operations per dispatch sequence;
this is configurable watchdog work, not an FPS estimate or an emitter count cap.

Studio Edit > Film resource budgets exposes geometry and rendering overrides
on a selected production-v1 film node. Edits preflight the actual shared
compiler and use the normal undoable graph mutation; invalid edits are rejected.
Export Settings exposes the export memory budget, with blank selecting the
profile default. Audio score budgets are described in [audio.md](audio.md).

### Production transform and camera precision

Production admission checks the authored control values **and** the values the
NFS1 shader actually reads. Inverting an animated transform needs more than
finite keys: its scalar interpolation and effective world transform must stay
usable by the CPU inverse and binary32 ray normalization. A decreasing
positive scale can round to zero inside a smoothstep. Static hierarchies use
their composed matrix and rounded cached inverse; a moving translation need
not invalidate a constant, well-conditioned world linear transform.

Camera admission follows the two rendering paths. Studio uses double-precision
raw shot poses during a transition; the GPU normalizes only the selected,
blended eye/target with the incoming up vector. A nonselected FP32 pose need
not form its own normalized basis. Its executed lerp intermediates must still
be finite, even at weight zero. The proof
accounts for binary32 storage, lerp subtraction and evaluation, device flush
of subnormals, and cancellation in the normalized cross product. It encloses
intervals between effective key and shot changes, preserves same-channel
correlations, and subdivides ambiguous intervals under a budget. A cut/step
does not execute the skipped lerp. There is no global world-coordinate cap.
Unsafe controls produce a shot or object diagnostic; rebase/space the
controls or use a step/cut where a discontinuity is intended.

The independent Python and native NFS1 package readers validate the scale
keys and their interpolants, the effective camera tracks and the active blend,
including the final shot tick, before upload. Their work bound derives from
serialized key and shot records, not the number of timeline ticks. These tests
exercise old package semantics and do not establish physical display or
audio performance.

The affine proof follows the same compressed links as `frameAt`: static objects
consume their packed inverse, while animated objects use the active position,
rotation and scale tracks and their logical parent. It checks the composed
linear transform against the FP32 ray-length envelope, and the affine offset
against finite FP32 range. Independent whole-track bounds are refined over
simultaneously active key intervals when necessary. In particular, different
axes and maxima at different times are not interchangeable. The numeric
decoder runs on older v1 tables as well; unused matrix hints on animated
objects are not interpreted as the active transform.

For live Euler rotations, the proof includes the [DXIL sine/cosine accuracy
contract](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/DXIL.rst#cos):
0.0008 absolute error per nonzero intrinsic argument in the ±100π-radian
domain. An active pose outside the guaranteed domain cannot establish an
invertible runtime rotation; this does not constrain a static precomputed
matrix. Exactly unaffected axes carry no trigonometric uncertainty.
Translation-only tracks use the actual constant linear kernel for Studio
pivoting and the same packed affine checks as all other GPU paths.


The historic exact-SHA frozen player used by the NW-07 256 KiB proof loads
only the scalar/vector parameter model. The exporter requires the full player
for NFS1 scene tables even without audio or History. The compact proof keeps
its existing byte budget; no size cap is applied to general film exports.
The complete scene decoder and its affine checks remain in the full player.

### Geometry-specialized ray intersection for masked surfaces

Production-v1 masked fields distinguish true ray boundaries from an SDF
epsilon band. Closed analytic box and sphere intervals preserve the local ray
parameter through authored translation, rotation and nonuniform scale. Convex
intersections clip these intervals, including a rotated regular repeat of plates
clipped by an ellipsoid. Root unions merge overlapping or touching component
intervals, so material coverage is not tested on internal seams. A convex
minuend supports subtracting disjoint primitive intervals; holes are open so
their true boundary contacts remain visible. A closed base exit is checked
even at the origin; a near-coplanar box face is conservatively evaluated by
the bounded SDF when its ray lies on a whole interval of possible contacts.
An expanded epsilon entrance is not an authorized coplanar contact: only
a zero sample can be accepted. If the first actual contact is rejected or
the interval only produced fringe samples, the result remains unresolved.
A cancellation-dominated sphere discriminant remains unresolved rather
than authorizing a nearby epsilon sample or an unproved miss. A genuine
separation is still a miss and a structurally exact axial tangent is a
single analytic event. A robustly exterior ray that is already moving
away may prove a miss over nonnegative distances even if the infinite
line discriminant was uncertain. An independently bounded cross-product
determinant can also establish a definite sign without projection
division; if both comparisons are ambiguous the geometry stays unresolved.
Isolated contact is visited once, starting inside exposes the exit and the
caller’s ray end stays exclusive.
The existing world-distance/author-ID comparison resolves object ties.

For centered repeat primitives strictly contained along every repeated axis,
a front-to-back grid walk visits only the ray's crossed cells, with an upper
bound of `1 + sum(counts - 1)`. Crossing a tied grid edge advances every tied
axis. The compiled plans charge interval passes, grid visits and coverage
evaluations to the existing production limit, and constants to the existing
static allowance. There is no authored component ceiling or extra SDF step
budget. Unsupported overlapping or generic repeats, smooth CSG, general subtraction,
nonaffine/deformed solids and unresolved binary32 cell progress use the bounded
SDF fallback. A Z-axis bend of thin box plates can use exact analytical
intervals only when a bounded covering proof over the complete clipping
ellipsoid places its projected XY ellipse inside the plate both before and
after the bend. All other bends stay on the ordinary field path. For an
affine displaced box or torus, the bounded SDF searches the necessary
local box expanded by displacement (if any), authored epsilon in child
units, and a finite-arithmetic guard. The field’s Lipschitz bound may be
pulled back along the actual ray. For a displaced box inside an unambiguous
noise cell, the value-noise gradient is bounded independently per axis by
the largest of the four adjacent corner differences times the quintic
derivative bound 15/8; that candidate step is clipped strictly before the
next cell face. Near cell faces and outside the resolved-coordinate range
only the globally safe step is available. The scene work budget includes
the eight-corner proof per available iteration. After an inconclusive march,
the displaced-box interval certificate may cover the complete search band
with outward rounded envelopes: the material proves the inclusive linear
or repeated window cannot be reached anywhere in a segment, or the signed
box plus quintic noise excludes zero throughout the segment. This exact
typed certificate resolves only an otherwise inconclusive search; it
never removes any concluded legacy epsilon-band result. It can also
establish the earliest covered contour within a short bracket: exclude
every preceding interval, enclose opposite endpoint signs, and prove the
entire bracket lies inside the authored material window. The existence
proof does not assume a unique root at tangencies. The displayed point is
the bracket midpoint (width at most one eighth of the authored epsilon),
but visibility compares the full outward world-distance bracket. A
competing unresolved lower bound at or before the winner's upper bound
can still affect the visible result, even when behind the midpoint.
Overlap with a competing hit or the exclusive ray end remains unresolved;
a confirmed blocker is sufficient in a shadow query. Neighboring noise cells are considered on both sides of a lattice
plane. The material uses the same timed centers as point shading, and the
point and interval evaluators share the fixed rotation coefficients. A
separate bounded proof budget charges interval/source operations and actual
cell bounds; it does not give the SDF more samples. No global setting,
surface tolerance, or number of samples is increased.
This does not change legacy unmasked lowering or introduce a graph or package
ABI.

A masked fallback that runs out of steps, or cannot advance, is unresolved
rather than a proven miss. The bounded renderer preserves this distinction
through primary, shadow, reflection and bloom data; the reserved negative
alpha/depth survives sampled History. Live RGB remains a best-effort preview;
explicit Common/Fallback/Inline DXR production readback reports
`film_ray_search_incomplete` with a non-success status and unresolved pixel
count. Known shadow blockers and unresolved intervals strictly beyond the
selected hit are decisive and do not taint the pixel. CPU and shader both
start disputed visibility at the earliest distance allowed by the same
field envelope, not at the broad leaf bounds. The CPU reference additionally
counts incomplete candidate searches even when hidden behind a resolved hit. Masked DLSS/DLAA render/guide export
is rejected explicitly because its vendor transfers cannot preserve this
diagnostic. Exact zero-length normals at CSG contacts shade consistently in
CPU and GPU without undefined normalization. Native optional DXR supplies the same geometry solver
with candidates, not an alternative surface or mask contract.

The unchanged NW-19 compiler graph reproduces the original K witnesses at
480000 and 1080000 ticks. The authored step setting remains 112. Independent
box/ellipsoid intervals establish true hits at local 9.5150613193 and
7.8185009295; the longer SDF searches return nearby epsilon-band hits, not
exact truth. At pixel (1144,996), tick 1080000, the old 8.0397472185 candidate
is outside the ellipsoid (exit 8.0369164661), and all true clipped plate
endpoints reject coverage. It correctly remains a miss. Dense repeat tests
compare ordered events against exhaustive independent slab truth. The named
native-proof crops and wider samples are distinct: a Full HD CPU raster
sample at tick 6253728 now resolves (1520,90), (1520,270), and (1520,450),
and the 260-point Cavern window includes (1500,228) and (1500,252). At the
latter two, material coverage can overlap the old positive epsilon band.
The exact fallback may only discard a previously unresolved ray after
covering it with a proof that no valid material sample can meet a true
zero; it continues to report unclassified tangencies or crossings. A
separate contiguous CPU raster near (1450,169) at this tick exercises
actual covered displaced-box sign-changing rays, not a second miss:
the earliest-root proof encloses local crossings near 3.89563 and
3.89926 without altering the 112-step SDF watchdog. These CPU and shader
compiler controls do not establish native performance, artistic fidelity,
or resolution of the separate Hotel Corridor hosted DXR mismatch.
