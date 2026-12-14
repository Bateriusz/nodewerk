# Retained composition — source12 / RDL8

High support task [#256](https://github.com/Bateriusz/nodewerk/issues/256)
adds a finite retained consumer with live geometry, image, material, model and
batch directories. Existing RGR1/RGR2 static groups share one depth bank and
the existing point-light/shadow machinery. A lit instance batch selects a
separate existing affine model for each instance without duplicating geometry.

The implementation includes source admission and Studio validation, ordinary
direct/linked lowering, Python/C++ package ownership, player bindings,
source-free distributed readers and independent Production program replay.
The Draft PR's structural checks and local shader compilation are distinct
from the required ordinary native execution and legacy byte-equality gates.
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

## Authoring

Use `nw.render.retained_passes@12.0.0` with dense numbered inputs
`geometry_0`..`geometry_3`, `image_0`..`image_3` and `model_0`..`model_7`.
The first of each is required. Every connected input must be used by the
surface program, and every referenced ordinal must have its corresponding
input. Geometries are existing `nw.mesh.assembly@3.0.0` or
`nw.mesh.assembly@5.0.0`; images use the existing channels15 version2
producer; models use the existing affine version2 recipe. Geometry inputs
may mix the two admitted assembly versions. Each assembly has one authored
material ID and source pass, preserved in its complete placement bank.

`surface_program` is a version1 JSON object. Material IDs are authored IDs;
geometry, image and model selectors are zero-based input ordinals. Array
order is semantic. For one lit geometry, image and model, the object is:

```json
{
  "version": 1,
  "materials": [{
    "id": 307,
    "role": "lit_mul2",
    "image": 0,
    "base_rgb": [0.125, 0.25, 0.5],
    "post_rgb": [0.5, 0.5, 0.5],
    "sampling": "uv0_wrap_aniso4_v1",
    "cull": "back"
  }],
  "batches": [{
    "geometry": 0,
    "material": 307,
    "models": [0],
    "casts_shadow": true
  }]
}
```

The material ID must match the selected geometry. A batch's model list is
its actual instance palette, with first-instance zero and the true list
length; five model ordinals produce five independently evaluated instances
of the same stored geometry. Camera and shadow vertex programs use the
same palette lookup and model recipe. All model recipes share the existing
clock and common scene translation.

Lit materials admit `uv0_wrap_aniso4_v1` or `uv0_wrap_trilinear_v1` and back
culling. Unlit materials use `unlit_mul2`, `uv0_point_wrap_nomip_v1`, back or
front culling, and cannot cast shadows. Base/post RGB components are finite
binary32 normal values or signed zero in [0,1]. The post shader multiplies
the sampled RGB by `post_rgb` once; the existing MUL2 blend state supplies
the blend operation. It does not insert a second factor of two in HLSL.

The existing camera, light, grade, aspect, duration and optional Subtract
screen-layer domains are retained. A shadow-selected light still owns and
clears all six faces when the scene has no casters. There must be at least
one live lit material batch.

## Bounded work and delivery

The aggregate limits are 64 prototypes, 2,048 instance-weighted placements,
16,384 stored triangles, 131,072 view triangles and 262,144 submitted
triangles. Every batch instance is charged in weighted placements, view
triangles and submitted work; stored geometry is counted once. For H shadow lights, C caster batches, B total batches,
L lights and B_lit lit batches, the draw count is
`6*H*C + 2*B + L*B_lit`, with a maximum of80. The existing model-radius
bound, RGR1/RGR2 step and noise limits, image domain and aggregate64MiB
image allocation also apply before shader compilation.

Ordinary direct output retains its64MiB buffer bound: FHD and QHD fit;
direct UHD does not. Only an already qualified containing film may use its
existing output exception. Linking relocates typed resource/root/shader
references while preserving palette ordinals, material bits and directory
order. A/B/A re-entry keeps the initialized geometry, table, recipes and
images live and disjoint from the other bank.

The existing geometry-recipe fingerprints are preserved. A package with
RDL8 additionally records `retained_composition_tables_v1`, binding each
actual owner table and its bytes. Production independently reopens the
source, lowers each selected bank, authenticates complete ownership and
checks every actual shader slot, including cache hits. A repeated source
uses the same initialized bank; a different source must own another bank.

The immutable table is a plain SRV at descriptor slot8/space0 and shader t8.
It uses a single-range descriptor table with ALL visibility: p0 for argument
INIT, p2 for geometry INIT and p1 in graphics. Existing barrier14 gives both
vertex and pixel stages read access. The recipe retains its distinct raw SRV
descriptor slot14 and authenticated INIT-only p3/t0 mapping. No generic
plain-SRV or combined-resource binding exception is broadened. The largest
new root costs9 DWORDs within the actual16-DWORD package limit.

## Independent motion and source storage

Renderer `nw.render.retained_passes@13.0.0` retains the dense producer
directories. Its `model_*` ports also accept `nw.scene.affine@4.0.0`. In
`transforms` version 4, a `cubic` term adds a scalar to its declared position
or rotation `axis` (`x`, `y`, or `z`), using `keys` of `[time, value]`. Each
term owns its existing phase multiplier, addend, repeat flag and gain. An
affine 4 recipe has at least one cubic term. `scene_translation` still
uses the existing translation-only affine 2 contract.

The renderer's `camera` version 2 takes independent `x`, `y`, and `z` cubic
lanes in both `position` and `rotation_turns`, and `time_scale` in [0,1]. Its
`projection` has `kind: infinite_source_window`, two independent `zoom`
and `center` values, `near`, and `storage_extent`. Original clip-space
offsets and integer-to-half-center compensation are applied in that order
before perspective division. The authored `content_aspect` fits a centered
destination inside the presentation canvas. The top-left active rectangle
of source storage is clipped to the smaller fitted dimensions. Output uses
exact texel loads at matching sizes and clamped bilinear sampling otherwise.
The existing Grade and Subtract follow the source sample. Pixels outside
the fitted destination are opaque black.

Each cubic lane admits 2–32 keys spanning 0–1 with at least 2^-16 between
stored keys. The compiler builds binary32 Hermite coefficients and admits
their outward interval, including rounding and signed subnormal flush,
before emitting source. The 16-lane and 128-key bank limits include all
six camera lanes. The extra charge is 128 work units per evaluated lane on
every relevant submitted vertex occurrence, with a 2^27 limit. The current
geometry, model radius, image, draw and output caps apply.

The versioned `retained_draws_v9` record has magic `0x394c4452`. The last
eight words of its 32-word header are source width and height, present
width and height, reduced aspect numerator and denominator, and two zero
words. The source targets own identical power-of-two extents from 2–1024
per axis and up to 524,288 pixels. Validators bind the exact source
viewport and both source attachments, the common present canvas and the
version 9 shader/root families. The existing RDL8 header and centered
camera viewport retain their original admission rules.

This capability covers Grid's source-sized foreground motion and view.
The original sky, source image passes and full Grid cue adoption are
subsequent work in [#112](https://github.com/Bateriusz/nodewerk/issues/112).
