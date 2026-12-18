# Ordered quad fracture in Common films

Set the optional `quad_fracture` member of a production-v1 film to use a
procedural fracture recipe alongside ordinary fields and selected convex
fields. The neutral editable graph is
[`fixtures/nw13/quad-fracture/neutral.nwgraph`](../fixtures/nw13/quad-fracture/neutral.nwgraph).
The route uses Common, untextured materials, one prepared state, and ordinary
point lighting and shadows.

The closed version 2 point-shadow policy can select both the finite point
lights and named ordered fracture object IDs. For either Common BVH, the
leaf policy runs before the fracture candidate, and the stock self-ignore
still uses the same logical scene ID. Version 1 retains its original scope.
See [point-light shadow participation](nw13-procedural-film.md#point-light-shadow-participation).

A version 1 recipe has an ordered `groups` array. Each group owns a stable
`id`, a `motion` object and an ordered `placements` array. Motion specifies
`seed`, `clock` as offset, span and action-tick denominator, the radial
`center`, `delay` as constant, distance coefficient, power and random
coefficient, Euler `rates` in turns per time unit, `extrusion` and `shrink`.
Optional `random_speed`, `normal_speed` and Y `gravity` advance each rank
after its delay. The source random stream advances seven draws per rank and
restarts per group.

Each placement names a grid or box primitive, its three integer tessellation
dimensions and a material. A grid uses Y dimension one. Ordered SRT arrays in
`before` and `after` enclose the optional vector-Perlin displacement. Each
SRT consists of scale, XYZ rotation in turns and translation. The noise
object specifies center, half size, frequency and amplitude. Zero frequency
components are valid. The `uv` SRT list can select the original side bits
with a `mask` and `srt` object. `uv_position` selects displaced positions
as its input. The optional `repeat` and `repeat_step` duplicate the primitive
procedurally. `inverted`, `outer` and `reflect_x` select ordered winding and
the uniform-scale world chart. Attach the recipe to a graph with an ordinary
stock field to retain ordinary film field and material ownership.

## Source-ordered releases

Version 2 keeps the ordinary preparation and hit ABI. Its groups declare
one `release` object, and the `motion` omits the radial `delay` field.

| Release kind | Fields | Source topology |
| --- | --- | --- |
| `bitmap_gradient` | `extent` is a power of two from 128 to 1024, `colors` are two ordered byte endpoints and `distance` scales the signed release offset | MinMesh grid in Z-major/X-major authored order, selected side mask 1 |
| `towards` | `target`, `distance`, `radius`, with the axis beginning at `motion.center` | GenMesh grid in original face order, selected positive-Y side mask 2 |

Bitmap release projects the placed source position through the ordered
`uv` SRT stages. Set `uv_position` to 1 and supply the projection and any
later UV controls as ordered SRT arrays. The compiler wraps the converted
Q16 coordinates and models the original signed gradient low-word filter.
A zero sampled low word leaves that rank stationary. Towards release uses
the projected face-center distance and the selected radius's inside/outside
branches in the authored chart. The disabled bitmap bit never removes a
rank or changes a neighbor's random draws. Each active rank adds its signed
offset to the authored clock before clamping elapsed to zero.

Source-ordered release accepts grids with a single lattice plane, one
declared side, explicit placements and a bounded ordered source transform.
The author derives all release data from the closed recipe. Common
evaluates the rounded source Euler polynomial and the selected kinetic
multiplication order on this path. These declarations do not expose
arbitrary rank arrays or shader text.

NFS version 5 accepts the strictly tagged NQF2 extension. Its directory
has magic `0x3246514e`, version 2 and prepared layout 1. The group final
word identifies the release kind, and placement word 10 names that group's
matching source topology. The old radial delay lanes at group byte
offsets 44, 48, 52 and 56 become the two closed clock scale/bias pairs.
Following the canonical rank rows is one
little-endian uint32 enabled word and one signed binary32 offset per
physical rank. The standard fixed table follows the release records. A
disabled bitmap row requires a canonical zero offset. Towards rows are
enabled. Both readers check exact span, profile/side/corner ownership,
offset domain, disabled encoding and the immutable swept interval with
the maximum positive enabled offset. NQF1 continues to use its original
layout, no release table, and the previous Common initializer.

Composed placement controls must fit the packed coefficient domain of
65,536 in magnitude. The check runs on the rounded composed matrices,
including each selected UV sequence, during admission and Studio preflight.

An NFS version 5 fracture tail owns group, placement and rank spans. Each
prepared rank has 24 position, normal and UV slots. Preparation computes
its padded world extrema from those same positions. Refit reduces the
prepared leaves along the existing balanced preorder tree. The immutable
swept hierarchy covers the admitted interval independently. Both package
readers regenerate canonical rank and corner order, including the declared
inversion, and verify exact alias ownership. Each immutable fracture leaf
must enclose the sweep regenerated from the packed controls. The readers
use the final packed shot endpoint as the maximum fracture action tick.
Fracture preparation clamps its action to that same endpoint. An ordinary
authored action clock stays inside the interval already, including held and
reversed spans and incoming linked-cue local ticks. The sample
query sees the same frozen interval for every candidate, orders closest
hits by distance, logical object and triangle, and stops a shadow query at
its first valid blocker. The front cap uses triangles 012 and 023, the back
654 and 764, and each side uses the first-corner fan with one quad normal.

Resource admission charges every candidate on both tree paths, independent
of their actual overlap. Work per pixel includes the stock march, selected
convex tests, frame reads, node traversal and fracture tests. Preparation
storage, topology, proof visits and geometry work have separate checks.
The neutral test uses the same authored limit for exact and one-short
admission. Probe DXIL measurements and full-scene timing remain separate
from the engine's work-policy units.

The accepted-hit rule compares the rounded recovered position with the
triangle's stored extrema and a guard of 2⁻¹⁰. Each prepared leaf uses
the larger 2⁻⁷ outward pad. For the admitted finite ray intervals and
coordinates, the ordered subtraction and division in the Common slab
test leave more than 0.004 world units after the position reconstruction,
margin rounding, division and FTZ allowances. A zero direction tests
containment. A quotient overflow on a nearly parallel nonzero direction
at an accepted interior position enlarges the slab interval. The
calculation covers accepted hit traversal. The renderer defines triangle
ownership in binary32, with closed edges and a determinant floor of 2⁻¹⁰⁰.

The integrated O2 and O3 Common emissions were inspected with frame and
branch caches both enabled, with frame caching alone, and with both disabled.
The audited candidate path reached 2,838 charged scalar, control, address
and read units. The audited node path reached 172. The policy charges
4,096 per fracture candidate, 64 per logical object for selection and
dispatch, and 256 per visited node. The extra allowance covers caller joins
and UV interpolation. Frame counters report the actual bounded alias
reads, possible gradient corners, RNG draw and jump counts, and vertex
writes independently of pixel work.

## Version 3 radial grids

Choose `production.quad_fracture.version = 3` for one to eight independently
clocked groups. This is the single-sample, stateless Common production-v1
route with ordinary untextured stock materials, SM6.0 and O2/O3. Turn off
shadows, reflections, effects and other optional production operators.
Start from an ordinary scene with a stock field. Use the existing scene
bounds to declare the entire motion, including gravity. The certified world
domain remains ±512 and maximum reach remains 256.

Each group needs a unique `id`, a `motion`, a `release` and exactly one
element of `placements`. For example, this group uses 8192 local action
ticks and the existing material `solid`.

```json
{
  "id": "panel",
  "motion": {
    "seed": 1, "clock": [0, 1, 8192], "clock_stages": [[2, -0.875]],
    "center": [4, 0, 1.5], "rates": [2, 2, 2], "random_speed": 8,
    "gravity": 96, "extrusion": 0.375, "shrink": 0.125
  },
  "release": {"kind": "radial", "distance": 0.125, "power": 0.3},
  "placements": [{
    "kind": "grid", "tessellation": [3, 1, 2], "material": "solid",
    "before": [[5, 1, 3, 0.5, 0, 0, 0, 1.375, 0]],
    "uv": [[8, 8, 8, 0, 0, 0, 0, 0, 0]],
    "outer": [[1, 1, 1, 0, 0, 0, 8, 0, 0]]
  }]
}
```

Position uses one X half-turn, X/Z scales 1–64 and translations up to 32
in magnitude. UV uses a separate scale of 1–16. List one to four rigid
outer SRTs outermost first with unit scale, Y turn up to half a turn and
translation up to 128 per axis. The ordered split and crease algorithm uses
the original ring and paired position and UV aliases. Each axis X,Z is
2–32, with XZ ≤ 512 and at most 768 accepted pieces across all groups.
Stored negative-Y faces become positive-Y fronts after the half-turn.
Logical IDs use the group name followed by a colon and the accepted ordinal.

The clock denominator equals the last shot endpoint, at most 2²⁴.
The single scale/bias stage accepts [1/16,2] and [−1,.25]. Its input is
the clamped local phase. Clamp the result from below at zero, add the
stored nonpositive release offset and clamp again. The offset uses the
squared pivot distance raised to `power` in [1/8,1] and multiplied by
negative `distance` of magnitude [2⁻¹⁰,1]. Both readers require one
certified binary32 rounding cell. The three center coordinates have
magnitude at most 64. Use extrusion [1/16,1] and shrink [0,.5].

Each uint32 seed initializes an independent stream. Seven draws per
accepted piece give XYZ velocity, an unused fourth draw and ZYX rotation
rates. Each rate has magnitude at most two turns per time unit. The sweep
uses the nonnegative speed limit 0–8 in both directions. Signed Y gravity
of magnitude at most 96 contributes separately. Authoring and readers
reject ambiguous normal intervals, excessive sweeps and over-budget grids.
A scalar normal uses two normalization stages with binary64 reciprocal
square root and rounded component products. The shader uses two bounded
binary32 reciprocal-square-root stages on the same cap and hard-side fans.

### Package and linked roles

NFS5 carries NQF3 with prepared layout 1. For G groups, R accepted pieces
and V compact bind vertices, the tail occupies exactly 32 + 648G + 104R +
32V bytes. Both readers recompute V as the sum of (X+1)(Z+1) and R as
the sum of XZ before allocating topology. They replay face order, raw and
First vertex IDs, UVs, ordered adjacency, fan normals, release words and
sweeps. Prepared geometry remains 24 vertices of 32 bytes per piece plus
one shared 16-byte tail. NFS6 ribbons require their existing NQF2 prefix.

A linked occurrence binds the authenticated recipe and child digest to
the selected local clock and scene resource. FilmPrepare, FilmRefit and
CSMain each carry the radial marker and use distinct scheduled slots.
FilmCompose remains separate. Synthetic package controls exercise this
routing. Native shader and device observations require their own evidence.
