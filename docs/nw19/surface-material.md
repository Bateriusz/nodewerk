# Procedural surface coverage and edge color

In an ordinary `nw13.scene` material, optional `surface_mask` is a
binary coverage window on **existing solid surfaces**, plus a color band.
It is not a volume, a postprocess, an alpha-blending/depth-sorting shortcut,
or a replacement geometry field. The initial lowering requires
`production-v1`; historical proof profiles and sprite materials reject it
instead of ignoring authored effects. Existing unmasked materials retain
their normal ray-march and material path.

Example normal authored scene data:

```json
{
  "sources": [
    {
      "center": [0, 0, 1],
      "core": 0.125,
      "strength": 1,
      "motion": {
        "amplitude": [0, 0, 4],
        "period_ticks": 48000,
        "phase_turns": 0
      }
    }
  ],
  "mode": "linear",
  "scale": 1,
  "bias": 0,
  "window": [0.8, 1],
  "edge_width": 0.035,
  "edge_tint": [0.1, 0.2, 1]
}
```

Source terms use signed strength and a radially attenuating influence,
clamped inside a nonzero core. The finite sum is scaled and biased, then
kept linear, wrapped to a fractional repeated band, or remapped to a sine.
Each optional center motion is sinusoidal in integer **action** ticks at
48 kHz, so segment freeze/reversal changes coverage consistently with the
objects, not the presentation clock. The closed ordered window accepts
surfaces. Near either endpoint, the edge blends the base color towards its
tint in linear color; zero width disables the tint. A material mask does
not add geometry, emit light, or change the packed scene ABI. Values
outside the finite float32 numerical envelope and windows that collapse
after float32 rounding are rejected. Work admission charges the capacity
for a mask evaluation at every possible ray step and the accepted hit's
tint; it does not depend on assumed visible sparsity.

The CPU coverage reference rounds the distance, accumulated potential and
scale-plus-bias before periodic remapping, at the same binary32 boundaries
as the shader's precise operations. This is important for wrapping: at a
bias of 524288, a contribution of 1/64 rounds away before taking the
fractional part instead of admitting a different surface in Studio. Both
signs of subnormal values are canonicalized to zero before periodic math (both when
authored and when produced by operations), matching the Common shader's
supported flush-to-zero behavior; a subnormal negative bias cannot wrap
to one. Both periodic modes explicitly subtract `floor(value)` instead of
relying on a compiler’s `frac` intrinsic for negative normal values.
CPU/GPU acceptance is still numerical, not a byte-identical result across
different math libraries, ray intersection and shading implementations.

The normal Common/DXR traces share the same mask/coverage decisions for
primary, reflection and shadow queries. A rejected surface does not stop
the ray: it skips the contiguous hit epsilon band (rather than accepting an
artificial second point on the same surface), and can find a later surface
in the same object or another object within the original ray-step budget.
The existing candidate bounds and exact distance/authored-ID rule remain.
If the near-band increment would round back to the same positive float32
distance, use the immediate representable successor as one step, not more
iterations, and reapply the original leaf and exclusive world-ray bounds.
The independent CPU reference traverses the same semantic controls.
NW-17 guide generation marks a newly revealed surface as prefer-current
when the mapped previous point failed that material's previous action-time
coverage; this is a guarded input to reconstruction, not measured SDK output.

To change an edge, color or phase, edit the normal scene JSON in the film
graph or its source document and regenerate with the ordinary importer.
The proof fixture changes coverage with time, follows a ray through a
clipped nearer surface to a farther accepted surface, and checks other-object
and color behavior. Its ordinary compile/export shader and Guide/DXR
lowerings are covered. Real hosted Windows playback, reconstruction and
artistic sphere/cell appearance remain separate evidence.


## Authored bias ramp and independent tint

An optional `bias_ramp` introduces a bounded linear transition between
`start_tick` and `end_tick` in **action** ticks. It uses
`start_value` before, and `end_value` after the transition. Values and
interpolation follow the existing binary32 contract. The point sampler
and conservative interval certificate resolve the same ramp at the same
tick. Static `bias` without a ramp is unchanged. The parser bounds
the numerical envelope for both ramp endpoints and the base bias.

With `edge_width: 0`, an optional `tint_window: [lo, hi]` selects full
tint strictly inside its interval, independently of the inclusive
visibility window. Coverage does not widen or narrow. A nonzero
`edge_width` and a separate tint interval are mutually exclusive.

## Optional diffuse light response

A material can select `diffuse_lobes` with an RGB `ambient` and up to
eight unique named `bindings`. Every binding uses the front color and
intensity of an ordinary scene light, plus separate RGB `middle` and
`back` values. Choose exactly one of `toward` (a world-space direction
toward the source, without a position track) and `linear_range` (a point
light with linear distance fade and normal position-track handling).
The material response is a clamped-cosine blend of front, middle and
back, multiplied by the tinted diffuse base. This deliberately
unshadowed, diffuse-only mode requires zero specular and metallic.
Other material paths retain the historical attenuation and shadowing.

Bindings still inherit the named light's frame-prepared intensity and
presentation-time gates. The material's separate linear range does not
expand the ordinary light's inverse-square influence or shadow BVH.
The source is resolved directly in a bounded list, with no added rays
and no change to the prepared light record or native ABI. Admission
separately reserves the used-material selector and the maximum named
light reads/blends per shaded hit, including lights outside the ordinary
BVH and the inactive-light gate. The charge covers every sample and
primary/reflection shading hit, not shadow-only rays. This does not
raise the existing admission limit.

Production film binds frame-prepared authored motion and cue windows.
The historical verification and inspection shaders instead admit only
static, unflashed named lobe sources, which they lower as fixed data.
A bound position track or a bound flash lane is explicitly rejected
for those profiles, rather than frozen in place or admitted with an
unbounded per-hit predicate. Unrelated ordinary lights keep their
historical behavior.

### Optional preparation of moving centers

`rendering.prepare_mask_centers: true` in a `production-v1` graph
opts into moving-center preparation. Static and unused sources require
no slots. Absent or false configuration preserves the previous shader
source and admission. The cache does not alter the packed scene or any
package/runtime ABI.

The main film entry reads the prepared action tick and initializes
every selected moving center exactly once per group. It calls the
same precise, flush-to-zero center expression as before and stores
the three binary32 words in a group-local `uint4` slot. All lanes hit
the existing preload synchronization before any trace, shading or
interval proof runs. Each mask site reads those words without doing
the motion arithmetic again, including Common and the inline query
specialization. Current and History-predecessor Main invocations
prepare their own group state from their own prepared action tick.
The separately dispatched preparation, refit and compositor don't
read the cache. Qualification and inspection do not gain mask support;
the mask status restriction on vendor reconstruction is unchanged.

Admission adds 16 bytes per slot to the actual group's static
allocation. It charges every initialization and lane predicate
conservatively to even one output pixel and charges shared loads
at every contact where animation arithmetic was removed. It does
not change geometry, spatial candidate admission or any configured
cap. These are conservative work units, not an FPS result; opting
in may cost more in a small scene or consume too much shared memory.

### Optional shot atmosphere and direct display

In a `production-v1` film, `effects.shot_atmosphere` is an optional
array of records keyed by existing, unique shot IDs. Absent or empty
has identical default shader output and resource admission. Example:

```json
{"shot_atmosphere":[
  {"shot":"example","fog":{"near":4.0,"span":26.25,"density":0.938,
                            "color":[0.706,1.0,1.0],"miss":"saturated"},
   "transfer":"direct-linear"}
]}
```

The shot follows presentation time, not the action clock. It applies
from the shot's start (inclusive) to its end (exclusive), including the
film endpoint if the final camera shot is configured. The feature requires hard cuts
into and out of configured shots and is not admitted for temporal
feedback, qualification/inspection profiles, or vendor reconstruction.

Fog and transfer are independently optional. Fog uses the camera-eye to
primary-hit distance, not forward-Z depth. Its gain is
`density * (2*p - p*p)` where `p` is the clamped fraction between
`near` and `near+span`. Optics scalars are normalized to binary32 with
subnormal values mapped to zero. The CPU preview evaluates the scalar
ramp from binary32 camera-eye distance, as the Common and Inline shaders
do, without changing geometry tracing or depth. After normalization,
`span` must be at least `2^-12` and at least twice the forward distance
between `near` and the next non-subnormal binary32 distance. This
guarantees a representable sample with a ramp fraction no greater than
one half above `near`; a narrow ramp cannot exist only between shader
distance samples and appear as a step. At `near=8192`, for example, the
minimum span is `2^-9`. This is a ramp-resolution contract, not a claim
that different tracers return identical hits or RGB.

The finite RGB target is blended after shading a primary ray, before
sample accumulation and particle compositing. A
reflection may contribute to the ray's radiance, but this distance still
measures the primary segment; this is not volumetric path integration.
The optional `miss` policy defaults to `unfogged`. `saturated` uses the
same density to blend over the normal missing-ray radiance.

The default `inherit` transfer leaves the prior film bloom and Reinhard
mapping enabled as configured. `direct-linear` presents finite RGB by
clamping to [0,1] after particle compositing, without applying the
inherited bloom contribution or grading. It is not a new bloom operator
and does not guess legacy pixel transfer. Title/fade compositing still
runs afterwards. Neither option changes depth, the reserved invalid
alpha, or halo status propagation.

Admission charges the conservative selector per lane, optional fog per
sample, and transfer guards per output pixel; it does not credit skipped
post work. It reserves 48 immutable scalar bytes for each used row, with
no added scene wire format or workgroup storage. These are bounds, not
native performance or screenshot-equivalence claims.

### Optional half-resolution colored bloom

A direct-linear production shot may additionally author a display bloom
record with finite unit RGB highlight and tint and positive bounded gain
(up to 16). Example:

```json
{"shot_atmosphere":[
  {"shot":"example","transfer":"direct-linear",
   "colored_bloom":{"highlight":[0.655,0.655,0.655],"tint":[0,1,1],"gain":5.328}}
]}
```

The already clamped display RGB is reduced by 2×2 averaging with edge
clamping. Extraction uses saturate(sum of RGB minus sum of highlight)
divided by three, quantized to a byte. A bounded projected tent (gain two)
and two pairs of separable triangular fades operate at half resolution.
Their scale is normalized to image height, not a larger primary ray
halo; no extra rays are dispatched. Sample locations use 1/256 half
texel units. Positive radial weights sum to 256 and line weights
sum to 25; integer bilinear accumulators and rounded byte storage
make stage boundaries explicit, including ties and odd dimensions.
The result is bilinearly restored, colorized and added before title/fade.
This is a fixed, bounded source-shaped display approximation, not the
original raster sampler, a transfer fit, SSAO, or a dynamic kernel.

The optional package uses the same canonical u0 image prefix as the
ordinary film. The two aligned half-raster scratch planes reserve one
dword per element each, including an independent invalid bit. No
scene-table layout, root signature binding, ray budget, depth or audio
change is needed. The ordinary Common and Inline pass share the exact
same post stages; Inline replaces only the Main ray shader. Exact
extract/tent/four H–V/compose dispatches are gated by presentation tick,
with global UAV barriers and present after compose. Inactive shots keep
Main's original title, fade, and image path. Without a configured row there is no
additional shader, package marker, resource byte, or dispatch.

Any nonzero sampling dependency with unresolved/nonfinite display
input preserves invalid status through all stages. In particular,
quantizing a tiny glow to zero is not a validity proof. CPU crop reads
the exact additional producer support before doing the same post, while
old halo dependencies and final RGBA shape are retained. The option
requires the existing production-v1 hard-cut stateless profile; no
History, verification/inspection or vendor reconstruction path is
silently substituted.

Admission reserves aligned image+scratch bytes under the existing
surface limit, conservative scalar constants and worst-pixel post
work. It also reports total work across rounded dispatch lanes; these
numbers are not timing measurements. The private source comparison
uses a duration-derived sensitivity offset only, without modifying
authored cue/sample timings; official decoded video timestamps and
physical GPU equivalence remain distinct evidence.
