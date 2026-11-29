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
