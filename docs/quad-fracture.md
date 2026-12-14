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

Composed placement controls must fit the packed coefficient domain of
65,536 in magnitude. The check runs on the rounded composed matrices,
including each selected UV sequence, during admission and Studio preflight.

NFS version 5 owns an NQF1 tail of group, placement and rank spans. Each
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
