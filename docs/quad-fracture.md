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
