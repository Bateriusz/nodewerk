# Selected convex stock fields

The ordinary production film renderer can intersect a declared convex stock
field directly. Add an explicit selection to the film's production JSON:

```json
"convex_fields": {"version": 1, "roots": ["solid"]}
```

Each root must exist and be used by a scene object. Version is the original
JSON integer `1`; duplicate members, repeated roots, unused roots and unknown
options fail admission. Root order has one canonical identity. Production
import, Studio budget edits and ordinary graph save/reopen retain the policy.

## Geometry and hit policy

Selected subtrees contain stock boxes, binary intersections, translations,
axis rotations and positive scales. They may share nodes with other roots.
Union, subtraction, smooth operations, repetitions, displacement and other
primitive types are not selected implicitly. An unsupported selected subtree
fails before shader generation.

The selected policy intersects the closed zero boundary. It is an explicit
change from the old sequence of epsilon-band field samples. The first
boundary at or after the allowed begin is returned: entry from outside, exit
from strictly inside, or begin when that point is on the boundary. A closed
tangent is a hit. The existing world ray end is exclusive. A segment that
starts inside and ends before an exit has no boundary hit.

Unselected roots retain their existing field march and authored step limit.
All ordinary primary, shadow and reflection queries use the selected policy
for a selected root. There is one plane pass and no second selected-field
march fallback. Material lookup, candidate distance/index tie order, prepared
transforms, native BVH traversal, camera, lights and clocks stay on their
ordinary paths. Common cs_6_0 and the optional inline-ray cs_6_5 compiler
targets support O2/O3. Reconstruction and the all-object `analytic_surfaces`
renderer reject this declaration.

## Canonical coefficients and finite arithmetic

Selected transforms use portable binary32 sine/cosine, reciprocal positive
scale and translation words. Their ordinary stock field functions retain
the original operator order and positive distance attenuation. These are
private copies; a shared node's unselected function keeps its original body.

The compiler composes each leaf's affine map as exact rationals, rounds final
plane coefficients to binary32 with round-to-nearest/even, and then flushes
subnormal results to signed zero. It does not normalize planes or simplify
the hull approximately. Exact inverse maps of the final rounded rows give
coordinate bounds for every leaf. Their intersection is compared with the
unchanged padded local bounds. A singular rounded map is rejected. A strictly
empty outer box lowers directly to miss only after the source discrepancy
proof below passes over both authored and encoded bounds. Empty support does
not exempt a root from the unchanged epsilon; narrowing may not erase a
regular authored solid. Caller-slab padding is unnecessary for an exact empty
wire set. An equal bound remains a closed contact. Empty hulls whose outer
boxes overlap remain subject to the finite boundary policy below.

Planes are embedded as exact hexadecimal float literals in four scalar
constant arrays. They add no resource, command or player ABI field and need
no per-thread array initialization. The clip helper uses precise ordered
scalar multiplication, addition, subtraction and division. It returns local
distance; the existing caller performs the single world conversion and
exclusive-end test.

Admission uses outward rational intervals, bounded per-operation storage,
and the actual prepared scene words. It checks transform and incoming-ray
ranges, coordinate padding, source/canonical coefficient differences,
endpoint reconstruction, ordinary field evaluation and the six normal
samples. Their combined field residual must fit the unchanged authored
epsilon. DAG expansion, rational construction and proof work are charged to
the existing geometry budgets before expensive expansion. Track envelopes
are reused without sampling the film duration.

Aggregate directed-proof storage uses the smaller of the authored geometry
memory budget and a fixed 64 MiB host ceiling. Its conservative charge includes
prospective rational arithmetic storage; it is separate from the 8 MiB limit
on a serialized shader or parameter field. Smaller authored geometry memory
and work budgets still fail before violating their bounds. The actual scene
byte policy continues to limit proof visits, and scene/resource admission and
both package readers keep their existing serialized and allocation limits.
An explicit production geometry work budget can cover a measured larger
compiler proof without changing the global geometry defaults or the separate
runtime candidate/pixel policy.

The certificate starts at actual finite local operands supplied by the
existing caller. It does not assert source/prepared angular identity or
universal host-libm accuracy. Its incoming normalization premise is a finite
squared input length in `[2^-80, 2^120]`, with finite zero-or-normalized
reflection normals. Selected runtime queries reject nonfinite operands and
out-of-certificate local scales. The CPU retains its source-pose inverse and
checks its actual inverse Frobenius norm once per selected object/tick before
sampling normals.

## Normals and boundary ambiguity

Normals still use six stock-field samples followed by the ordinary inverse
transpose. Selected normalization rescales a finite nonzero gradient before
precise normalization. A zero or all-subnormal gradient has the defined zero
normal response: the geometry retains its depth/material and occlusion, while
direct cosine lighting is zero. Reflections retain their ordinary zero-normal
behavior. Unselected normalization remains unchanged. Mixed scenes with a
Section Loft retain its existing stencil for the unselected field.

Nonfinite or out-of-range normal results have a defensive zero response, but
are invalid domains for regular-surface acceptance. Admission must exclude
them; regular source and native witnesses must not use that fallback. Small
changes in selected nonzero normals are possible because of rescaling.

Near a tangent, starting surface or uncertain endpoint, finite arithmetic can
change entry/exit ownership or hit/miss. Depth can differ by the finite object
chord, and a competing material or shadow boolean can change. The policy does
not promise a uniformly small image error in this boundary class. An
unambiguous missed hit outside the certified enclosure is a failure. Source
acceptance remains responsible for the actual consequences of ambiguous rays.

## Work and verification

For field weight `w` and plane count `P`, selected candidate work is
`48*P + 128 + 6*w`. Unselected candidate work remains
`(max_steps + 6)*w`. The existing spatial cohort is applied to those mixed
per-object weights, followed by the existing ray/light/reflection/sample
multipliers. Normal work is conservatively charged per candidate even though
the full sampler runs for the final visible hit. Selecting this policy does
not increase rendering resource budgets. An authored geometry work budget
also bounds construction and host proof; its admission does not override the
separate runtime candidate/pixel limit.

The pinned O2/O3 Common and inline-role audit bounds the completed plane path
by 47 scalar/control operations. The 128 fixed units cover 60 for guarded
clipping and endpoints, 46 for selected normalization including the inverse
transpose with each multiply-add counted as two operations, 11 for the
existing candidate/world-end predicates, and 11 for generalized indexed
selection including its consuming branch. The existing six-field sampling
model, shared pose/slab/dispatch and hit-position plumbing remain the baseline.
These are conservative admission units, not an instruction count for the
complete shader or a runtime speed claim.

The declaration enters ordinary independently reconstructed source-role
demands for CSMain, FilmPrepare and FilmRefit. Authenticated child source and
the canonical root selection bind expected coefficients and operations; a
shader marker alone is not authority. Portable regressions cover declaration,
support, range, CPU, edit, mixed-cost and source-role contracts. Real pinned
DXC operation checks and bounded prepared Common execution establish separate
claims. Optional inline-ray compilation is not evidence of hardware execution.

The reviewed design and closure are recorded on
[PR #243](https://github.com/Bateriusz/nodewerk/pull/243#issuecomment-7679469502)
and its [arithmetic clarification](https://github.com/Bateriusz/nodewerk/pull/243#issuecomment-7679576034).
