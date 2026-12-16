# Unlit UV materials and ordered planar layers

The ordinary Common film renderer supports two optional version-1 production
fields: `unlit_uv` and `ordered_planar_layers`. They retain ordinary opaque
geometry and the existing prepared scene. Their finite declarations specialize
the primary shader; they add no scene-wire record, texture resource or bitmap
virtual machine. Without either field, the previous lowering remains unchanged.

These fields require a production-v1, stateless, single-sample Common scene,
one fixed base shot, at most 256 units of primary reach, and no reflection,
particle, media, analytic-surface or other surface-material mode. Existing
source camera optics, named point lights, ordered source fracture and ribbons
can coexist with them. A standalone UV/planar selection accepts cs_6_0 O2/O3;
existing features retain their own narrower compiler requirements.

## Unlit material ownership

`unlit_uv` contains exactly `version` and `materials`. Version is the JSON
integer 1. The nonempty material map contains at most eight existing, used
material names. Every row must list each object using that material exactly
once. Owner identifiers are distinct positive integers below `0xffffffff`.

Selected materials have alpha 1, metallic/specular 0 and zero ordinary
emission. They bypass ordinary ambient and point lighting. Where point
shadows are active, every selected object must be explicitly excluded from
`point_shadow_casters`. An object cannot also be a finite receiver, a
generated fracture row or an opted-in convex field; a selected material cannot
also be a named source-light receiver.

### Box UV field

A box row has exactly `owner,objects,kind,uv,phase,texture`, with kind
`box_noise`. Objects use an ordinary `nw.geom.box`. Their packed local half
extents own the mapping, before any object or parent placement.

```json
{
  "version": 1,
  "materials": {
    "unlit-panel": {
      "owner": 101,
      "objects": ["panel"],
      "kind": "box_noise",
      "uv": {
        "units_per_local": 1,
        "wraparound": true,
        "transform": [[0.5, 0.25, 0], [-0.25, 0.5, 0]]
      },
      "phase": {"kind": "frozen", "value": [0.125, 0.375]},
      "texture": {
        "seed": 29, "frequency": 4, "octaves": 2,
        "persistence": 0.5, "amplitude": 1, "contrast": 1,
        "low": [0.1, 0.2, 0.3], "high": [0.3, 0.5, 0.7]
      }
    }
  }
}
```

`units_per_local` is a scalar in [2^-16,1024]; the UV transform has two affine
rows of three coefficients in [-1024,1024]. Cube faces use the order -X, +X,
-Y, +Y, -Z, +Z. Equal nearest-face distances choose the smallest ordinal.
Wraparound joins the four side faces in order 0,4,1,5, retaining each side's
offset **before** the UV affine. Bottom-origin placement belongs to ordinary
object placement and does not shift these centered local coordinates. The
compiler encloses all face-corner UVs and the ordinary field's epsilon halo
within [-4096,4096], including a floating-point reserve.

A frozen phase has exactly `kind,value`, with two offsets in [0,1]. An
animated phase has exactly `kind,viewport,scene_scale,offsets`:

```json
{"kind":"source_noise16","viewport":[0.25,0.75,2400],
 "scene_scale":1.5,"offsets":[0.125,0.375]}
```

The viewport offset/span is nonnegative, has a positive span, and ends at
or below 1. Its duration must equal the child scene's integer tick duration,
at most 2^24. Scene scale is in [0,4]. Camera, named-light and ordered-release
viewport ownership must agree when present; the named-light scene scale must
also agree. Separately rounded binary32 operations evaluate
`scene_scale * (offset + span * (tick/duration))`. The two shifted values use
the finite source 16-bit animation-noise lookup. This is separate from the
modern continuous color texture. It reuses the existing canonical permutation
producer. Each animated binding initializes one shared float2 in lane zero;
all lanes cross a barrier before any sample uses it.

### Latitude sky

A sky row has exactly `owner,objects,kind,latitude,horizon,detail`, with kind
`latitude_sky`. Its geometry is a static concentric `nw.geom.subtract` of two
ordinary spheres. The inward radius is positive, the outer radius is at most
256, and the shell thickness must be at least eight field epsilons. The
complete camera-eye domain must remain inside the shell's air region with
certified clearance. A solid enclosing sphere is not an equivalent receiver.

`latitude` contains RGB `bottom,top`. `horizon` contains `center,width,color,gain`:
center in [0,1], positive width in [2^-16,1], RGB color in [0,1], and gain in
[0,8]. `detail` uses the texture record below with at most two octaves.
Canonical local longitude/latitude has no extra vertical UV translation.
The latitude interpolation, bounded horizon band and detail are added and
saturated. The visible shell owns an ordinary opaque hit and depth.

### Bounded modern texture

The texture record contains exactly
`seed,frequency,octaves,persistence,amplitude,contrast,low,high`. Seed is a byte;
frequency is a power of two in 1..128; octaves is 1..4 and its highest
frequency is at most 256. Persistence and RGB endpoints are in [0,1];
amplitude and contrast are in [0,8].

The field periodically wraps both lattice axes, hashes four corners using
the ordinary integer mixing primitive, interpolates with a quintic fade,
and normalizes the octave sum by its positive weight sum. It then applies
`saturate(amplitude * lerp(low,high,saturate(.5+contrast*(noise-.5))))`.
All records are closed. Duplicate JSON members, booleans in numeric fields,
nonfinite values, and nonzero authored values lost to binary32 are rejected.

## Paired affine planes

`ordered_planar_layers` contains exactly `version,sky_material,planes`.
`sky_material` must resolve to one registered sky-shell object. The plane list
contains 1..8 rows with exactly these members:

```json
{
  "owner":303,"instance":0,"rank":0,"material":404,
  "origin":[-2,-2,2],"u":[4,0,0],"v":[0.125,4,0],
  "front":1,"blend":"add",
  "texture":{
    "seed":29,"frequency":4,"octaves":2,"persistence":0.5,
    "amplitude":1,"contrast":1,"low":[0.1,0.1,0.1],"high":[0.3,0.3,0.3]
  },
  "glow":{"center":[0.5,0.5],"radius":[1,1],"plateau":[0,0],"alpha":1,"power":1}
}
```

The rectangle is `origin + a*u + b*v` for a,b in [0,1]. The basis can be
skew: admission computes the full Gram inverse, checks its condition and
corner reconstruction, and retains conservative support bounds. The
complete camera domain must have positive clearance from its plane. Corners
and conservative bounds fit both the declared scene and the finite ±512
domain. A nearly parallel ray is rejected before division can overflow.

Owner/instance pairs are unique; ranks strictly increase. `front` is integer
+1 or -1 relative to `cross(u,v)`. One facing side contributes; the back side
mirrors U. Blend is `add` or `subtract`, with the latter computing D-S.
The same texture record supplies RGB. Glow has two-component center/plateau
in [0,1], radius in [2^-16,2], alpha in [0,1], and power in [2^-8,4]. For
`d=max(abs(uv-center)-plateau,0)/radius`, its weight is
`alpha*(1-pow(min(dot(d,d),1),.5/power))`. This continuous field does not claim
historical Q15 texture pixels.

The primary shader carries a no-hit/opaque/sky tag beside the **same** sample's
projected depth. After ordinary display conversion, each row tests its finite
near/far interval and LEQUAL against that depth. Sky and no-hit winners are
excluded. Eligible layers blend in rank order, saturating and quantizing to
Q8 after each operation without writing depth. Ordered ribbons follow, then
the linked Glare/title schedule. No second opaque trace or depth-based guess
of sky ownership is used.

## Cost, validation and source translation

Admission counts every selected lookup, octave, animated phase, plane visit,
and generated shader byte before export. The fixed planar work reserve is
384 units plus 160 per octave, refined upward from R3's prospective 192 to
include Gram/intersection, glow, texture setup and blend. Box/sky mapping,
every selected object predicate, 512 units per animated binding per group,
and dispatched work remain separate report fields. These are conservative
admission weights, not a timing or throughput claim.

One live phase consumes eight shared bytes. Planar ownership adds one uint
per tile pixel. The ordinary cache planner reserves both before choosing
optional caches and retains the stock shared-memory ceiling. NFS and prepared
resource allocation are unchanged. Independent source-selected role replay
binds both new markers to CSMain and checks their absence from helper roles.

The neutral suite covers face charts, phase ownership, periodicity, affine
skew, paired-side U, near/far/depth and edge rules, order/saturation,
sky exclusion, omission, resource refusal, source-free package admission and
Studio edit/save/reopen/undo/rollback. Original-demo comparisons remain on
the existing explicit source/qualification routes.

For Debris, the approved translation preserves source ownership and clocks
while declaring modern palette/field choices, an analytic sky, deterministic
Tumble cache initialization and explicit cloud order. Original bitmap pixels,
previous-playback cache history and material-pointer draw order are outside
that scoped claim. Full cue acceptance still requires its complete source
occurrence/material/caster mapping and the ordinary CODE, native and final
qualification exits; these reusable consumers alone do not close a demo.
