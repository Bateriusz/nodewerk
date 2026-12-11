# Retained image and rigid fragment operators

The retained route expresses a procedural producer image and fragment
receivers as ordinary editable graph operators. Source validation, ordinary
export, linked films and Studio use the same source and lowering. It uses the
existing Common D3D12/SM6.0 profile, `.nwgraph` v1 container and `.nwp` v1
container. The exact execution contract is
[RDL1/RDL2 ownership](nwp-format-v1.md#retained-rgb-and-fragment-ownership-rdl1-and-rdl2).

## Typed source closure and versions

| Operator | Inputs | Output / residency | Parameters |
| --- | --- | --- | --- |
| `nw.mesh.assembly` | none | `out: mesh(logical)` | `recipe` |
| `nw.mesh.fragments` | none | `out: mesh(logical)` | `recipe` |
| `nw.texture.render_once` | `mesh: mesh(logical)` | `out: texture(logical)` | `materials`, `camera`, `mips`; v2 also `rgb_curve` |
| `nw.render.retained_passes` | `texture: texture(logical)`, `mesh: mesh(logical)`; optional ports below | `image: image(gpu)` | `duration_ticks`, `content_aspect`, `camera`, `lights`, `grade`, `output_view`, `observed_image`; v2 also `receiver_materials` |

All four operators support `@1.0.0` and `@2.0.0`. Every retained node in one
reachable closure must use the renderer's version. Assembly, fragments and
render-once nodes are initialization-only. The renderer feeds the existing
`nw.render.present@1.0.0` terminal. Recipe, material, camera, light, grade and
receiver-material parameters contain strict JSON with exact declared keys;
unknown fields, dead nodes, foreign ports and unexpected dependencies reject.
The implementation schemas are in `tools/nw06_retained_contract.py` and the
checked source interpretation is in `tools/nw06_retained.py`.

V1 optionally accepts `texture_aux` as a second independent producer image;
its one receiver samples image 0. Its source, numeric bounds, generated shader
bytes and RDL1 wire bytes remain frozen. V2 optionally accepts the pair
`mesh_aux` / `texture_aux`. Either both ports are present or neither is.
Producer, assembly and fragment nodes cannot be reused under two owned roles.

V2 `receiver_materials` is an object with `version: 1` and one or two `rows`.
Each row contains exactly `id`, `ambient`, `mesh_input` and `texture_input`.
The admitted pairs are `mesh` → `texture` and, when declared, `mesh_aux` →
`texture_aux`. Each appears exactly once, with a distinct integer material ID
in `0..65535` and three ambient values in `[0,1]`. Row order does not change
receiver order: the primary pair is ordinal 0, the auxiliary pair ordinal 1.
The v2 `lights` object omits the v1 global `ambient` field because ambient is
owned by each receiver. It retains exactly the existing directional then
point light, six shadow faces each, and their fixed shadow contract.

## Editable producer geometry and ranges

Assembly JSON contains `version`, `prototypes`, `placements` and `transform`.
V2 also permits `range_order`. A prototype carries an integer ID, a supported
primitive (`box`, `grid` or the existing closed `cylinder8`), tessellation,
flags and SRT. The SRT array is scale XYZ, rotation XYZ in turns, then
translation XYZ. Placements name an owned prototype and material, followed by
ordered steps; v2 additionally requires integer `source_pass` in `0..65535`.

Existing steps remain `position_srt`, `uv_srt`, `select_box`, `drop_faces`,
`invert`, `uv_project` and `bend`, with their existing finite operands and mask
semantics. No new primitive or general mesh language is implied by v2.
Transforms, selection and deletion remain editable source operations, not
uploaded final vertices. Each declared prototype and material must be live.

V2 groups surviving triangles by `(material, source_pass)`. By default, ranges
follow palette order and ascending source pass within each material. An
explicit `range_order` is an exact permutation of all live pairs; missing,
duplicate or foreign pairs reject. The same material can therefore appear in
multiple nonoverlapping ranges without duplicating or merging those source
passes. Each range owns an exact contiguous expanded index/vertex interval.
All darken ranges must follow all opaque and cutout ranges. This is the
declared adapted draw order, not original multipass material parity.

The material palette remains version 1 with up to 32 rows per image, each
containing `id`, `kind`, `state`, `color0`, `color1`, `period` and `modulation`.
Admitted analytic patterns are flat, brick, rust, garage, glass, cutout, sign
and darken. Pattern/state consistency and terminal darken order are checked.
A source material ID records ownership; it does not select hidden engine or
demo behavior.

Producer camera fields remain `position`, `rotation_turns`,
`projection_scale`, `near`, `far`, `ambient` and `default_light`. V2 admits
near in `[.0625,256]`, far in `[32,4096]`, with `near < far`. V1 retains its
near maximum of 16 and its existing interpretation. Producer images and
depth targets remain exactly 512×512 regardless of the presented extent.

## RGB correction before every mip

`nw.texture.render_once@2.0.0` requires `rgb_curve` in one of these closed
forms:

```json
{"version":1,"mode":"identity"}
```

```json
{"version":1,"mode":"wz3_hscb_rgb","contrast":1.25,"brightness":1.5}
```

Identity bypasses correction exactly. The HSCB form represents the selected
RGB power/gain operation with identity hue and saturation; it does not expose
an arbitrary HSV curve or imported lookup data. Contrast is in `[.125,4]` and
brightness in `[0,4]`, both canonical binary32 values.

The generator squares contrast in binary32, then evaluates the 1,025-entry
source equation at Decimal precision 80 with round-half-even arithmetic:

```text
T[j] = truncate((((32*j + 0.01) / 32768) ** squared_contrast)
                * 32768 * brightness),  j = 0..1024
```

For each input byte `c`, let `v = (c << 7) | (c >> 1)`, `j = v // 32` and
`f = v % 32`. The derived 256-entry RGB table is
`min(32767, T[j] + ((T[j+1] - T[j]) * f >> 5))`. This specifies nonnegative
integer truncation and interpolation without a GPU `pow` dependency. The
table is generated from editable scalars, never stored as source image data.

`RetainedPackCS` reads the producer RGBA8 color, expands all four channels to
RGBA15, corrects only RGB, stores that corrected working level 0 and packs
level 0 with `value >> 7`. Nine ordered mip reductions read the preceding
corrected RGBA15 level, round each four-texel sum with `(sum + 2) >> 2`, store
the next work level and pack it with `value >> 7`. Alpha receives no curve.
The sole `mips` value remains `wz3_rgba15_full`; all ten levels occupy the
existing 349,525-texel image/work banks. There is no added image allocation or
per-frame correction.

For the selected contrast 1.25 / brightness 1.5, byte 128 maps to 15-bit
16,742 and packed byte 130. The heterogeneous 2×2 input `[0,0,0,255]` gives
first-mip byte 64 when corrected before reduction; applying correction after
reduction gives 44. Uniform image samples alone do not prove this ordering.
Canonical scalars, derived lookup and generated PackCS are included in source
replay. A stale identity or different curve shader cannot satisfy that replay.

## Receiver geometry, local random sequence and motion

Fragment JSON contains `version`, `branches`, `extrude`, `flatness` and
`motion`. Each branch owns its primitive, ordered steps, optional Perlin
displacement, `uv_source` and `uv_srt`. V1 ends with translation. V2 ends with
the nine-component `post_transform` SRT and preserves this order:

1. Apply primitive SRT and the ordered mesh steps.
2. Apply the declared selected displacement.
3. Generate UVs from the chosen position or UV source and apply `uv_srt`.
4. Apply `post_transform` to positions.
5. Generate the rigid fragment geometry and attributes in source traversal order.

The post transform cannot be moved ahead of position-derived UV generation or
displacement without changing source meaning. The existing normal adjacency,
extrusion, triangulation and source RNG approximation remain explicit. Each
receiver restarts seed 1 with its own local face 0 and `zyx` rotation draw
order; concatenation changes global storage offsets, not its local random
ordinal or source face ID.

Each receiver retains its own motion center, rotation rate, gravity, delay
parameters, outer translation and affine clock. V2 expands only
`time_offset` to `[-16,16]`; `time_scale` remains `[0,16]` and
`source_time_scale` `[0,1]`. For the ordinary normalized cue-local tick `u`,
the generated arithmetic is
`time_scale * (source_time_scale * u) + time_offset`, followed by each
fragment's `tau = max(0, time - delay)`. No clamp is inserted before the affine
expression, and one receiver's clock cannot alter siblings or the camera.

One pose dispatch writes posed model coordinates for the combined bank. Camera
and shadow vertex helpers use the same fragment/receiver range selection and
apply that receiver's outer translation after pose multiplication. Ambient
and both light shaders retain its material and model-space attenuation basis.
Each image-multiply draw binds that receiver's image. Identical camera
position code across its ambient/light/post roles preserves EQUAL depth.

## Capacity, observation and linked return

V2 limits are aggregate across the paired bank: at most 2,048 placements,
16,384 producer triangles, 1,536 receiver fragments and 80 draws. Per-image
limits remain 64 prototypes and 32 palette rows; each placement has at most
48 steps. Increasing the image count does not multiply the aggregate limits.
Source admission checks counts before lowering allocation/dispatch sizes, and
both wire readers independently check the derived ranges and exact resources.

`output_view` is `receiver` or `retained_level0`. `observed_image` must name
an actually declared image (0 or 1). Level-zero observation requires a 512×512
presented extent and runs the same initialized producer and complete receiver
body. Selecting image 1 only changes the final image selection, not the
producer/receiver ownership. Different output extents require their own
allocation, viewport and output program; they are not whole-program identical.

Ordinary linked raster films retain the existing FHD, QHD and UHD profiles.
They share only the clock and presented-output aliases. The same exact child
graph and extent reuse one initialized private bank and the same local body on
return; an intervening v1 child owns a separate bank. Studio invalidation must
rerun the complete affected retained INIT chain after a producer edit,
including corrected pack and dependent mips.

The minimal examples in `fixtures/nw06/retained-clothing` exercise two source
producers and one selected face per receiver, two 512² image observations,
ordinary FHD receiver/clock controls and v2/v1/v2 return. They are bounded
functional inputs, not the complete authored facade product. Portable source,
ownership and arithmetic checks do not claim native pixels, physical image
parity, playback performance or the original material appearance. Those
observations retain their separate approved evidence and acceptance scope.
