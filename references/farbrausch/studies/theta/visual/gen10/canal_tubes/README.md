# Gen10 canal: seven actual tube owners, finite topology work witness

This source-only demand witness accounts for seven real previously omitted
always-on `scene.generationcanal` tube owners, not a reconstruction of their
random geometry or a stock renderer admission. It reads only the pinned
authorized visual source, never audio or a soundtrack. Existing staged
master, source gate times and historical target state remain unchanged.

Each original source chain reads `mesh.rohrcylin32` (Cylinder162984 with
6 sectors, 32 longitudinal segments, mode2, radial thickness subdivision1;
MatLink163624 `mat.FruitShadow`; Store164336). The seven loads individually
scale, select randomly, extrude once in mode3, crease, place, then feed
Add161872 → placement162376 → Add162704 → named canal Store162760. The
actual saved source seeds in editor order are 0,1,2,3,4,4,4, with ratio128;
all exact source offsets, placements and control words are checked and
recorded. Repeated seed4 does not conflate distinct placed owners.

## Unconditional topology cardinality

The pinned [GenMesh cylinder, ring and cap triangulation source](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L3566-L3690)
starts with a closed ring, extrudes 32 strips and triangulates each hexagonal
cap with a new fan center. An independent enumerated closed topology has
200 topological vertices, 402 topological edges, 204 faces (192 side quads,
12 cap triangles), 396 input triangles and 804 directed face corners.
Topological vertices are **not** the source's final aliased vertex-record
count. Mode3 sets `mode&1`, so [IsBorderEdge](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L1136-L1146)
treats each selected face's directed edges as borders, regardless of neighbor
selection. [GenMesh::Extrude](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L1535-L1570)
adds one side quad per such border; original count1 means at most804 new
quads. The unconditional bound is 2,004 triangles per tube, 14,028 across
seven distinct occurrences, independent of the actual random pattern.
Creases alter attribute aliases, not these topological face counts. This
is not a rendered or native memory/work bound.

## Conditional tighter demand, no historical seed/compiler assertion

The pinned [source random selector](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp#L4068-L4087)
consumes one PRNG word per edge, per stored vertex (before alias selection
copy), then per face, comparing the high byte to ratio128. Its material
predicate can only reduce selected faces. The [pinned random generator](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/_types.cpp#L41-L119)
uses four warmup outputs with seed XOR, then two linear-congruential steps
per output. The signed seed initialization arithmetic is tested **under
32-bit x86 two's-complement wrapping and truncation toward zero**; this is
a conditional source arithmetic model, not an assertion about the archived
executable/toolchain or historical configuration.

Rather than assume the exact number of aliased vertices created by the
original cap and seam creases, the proof enumerates every possible stored
vertex count from200 to804 inclusive. Lower bound: each actual topological
vertex has at least one reference; upper bound: source ring/bridge and
crease create referenced vertices, no source operation before selection
introduces an orphan; each record therefore owns at least one face corner.
This deliberately broad bound does not claim an exact alias roster. The
source face insertion order is two original cap faces, 192 appended side
quads, then ten new cap fan faces. Each potential PRNG face selection is
weighted by its face degree, even if a material check would suppress it.
The conditional maxima of selected faces and selected directed edges may
occur at different possible record counts; the receipt keeps the edge
maximum witness count separately.

For seeds0–4 the maximum resulting triangles are 1,288, 1,242, 1,290,
1,276 and 1,342, respectively. All seven source owners sum to at most9,122
triangles under these explicit conditions. The unconditional14,028 bound
remains if source alias-count, face-index or historical integer arithmetic
conditions are not established. No exact PRNG selection, tube positions,
normal/UV generated attributes, full scene/material work, retained recipe
admission or actual original display claim is implied. Any real source
reconstruction must retain original source selection/alias semantics.

## Reproduction

```
PYTHONPATH=tools python -O references/farbrausch/studies/theta/visual/gen10/canal_tubes/source_tubes.py ORIGINAL.k
```

The Python entrypoint checks exact source operands, closed topology and
independent affine recurrence against sequential PRNG for all enumerated
face-selection windows. Optional standalone integer-only C++ check (not
Nodewerk native/rendering execution): compile `prng_check.cpp`, save its
stdout to a new file, and invoke the Python witness with `--compare-cpp`
pointing to the saved file. It compares all 7,050 source arithmetic words
across seeds0–4. `--write-receipt` accepts an unused destination only.
