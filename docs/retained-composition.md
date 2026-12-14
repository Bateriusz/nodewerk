# Retained composition — source12 / RDL8

High support task [#256](https://github.com/Bateriusz/nodewerk/issues/256)
adds a finite retained consumer with live geometry, image, material, model and
batch directories. Existing RGR1/RGR2 static groups share one depth bank and
the existing point-light/shadow machinery. A lit instance batch selects a
separate existing affine model for each instance without duplicating geometry.

The initial implementation increment supplies the source-free directory,
capacity, canonical draw schedule, root and compute-role planner. Source
admission, lowering, cross-language package ownership, player, editor and
independent replay integration are subsequent increments in the same Draft PR.
This document does not grant native or full original-demo acceptance.

The new typed table is `retained_draws_v8`, magic `0x384c4452`, version8,
inside existing NWP version1. Its INIT, surface and output families have
the exact `.v8` suffix. All legacy families retain their own encoding.

| Directory | Finite bound |
| --- | --- |
| Geometry |1..4 existing RGR1/RGR2 groups|
| Image |1..4 current square channels15 chains|
| Material |1..4 lit-MUL2 or unlit-point-MUL2 rows|
| Model |1..8 current affine recipes|
| Batch |1..12, each1..32 model ordinals|
| Light |1..8 points, at most4 shadow sets|

Every declared owner is live. The aggregate geometry, image, model, draw and
triangle-work limits remain mandatory; instanced work is charged for every
use. The80-draw cap remains unchanged. Neither proxy owners nor source-domain
expansions are introduced by this consumer.

The immutable table is a plain SRV at descriptor slot8/space0 and shader t8.
It uses a single-range descriptor table with ALL visibility: p0 for argument
INIT, p2 for geometry INIT and p1 in graphics. Existing barrier14 gives both
vertex and pixel stages read access. The recipe retains its distinct raw SRV
descriptor slot14 and authenticated INIT-only p3/t0 mapping. No generic
plain-SRV or combined-resource binding exception is broadened. The largest
new root costs9 DWORDs within the actual16-DWORD package limit.

Full original Grid geometry/sky/images, independent camera and cubic motion,
projection, source material and shadow equivalence, and postprocessing remain
separate parent-task work. This reusable operator does not replace a shipping
scene or close original-demo fidelity.
