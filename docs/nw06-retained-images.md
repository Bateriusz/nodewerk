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

All four operators support `@1.0.0` and `@2.0.0`. Within these two versions,
every retained node in one reachable closure uses the renderer's version.
The separate [v3 static consumer](#static-mesh-and-procedural-image-consumer-v3)
pairs existing v2 mesh/image recipes with its v3 renderer. Assembly, fragments and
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

## Bounded R3 native observation

[`debris_clothing_native.py`](../tools/ci/debris_clothing_native.py) implements
the [approved R3 witness](https://github.com/Bateriusz/nodewerk/issues/111#issuecomment-7590576909)
inside the existing Debris native role. It reuses the qualified stock Studio
reader through `theta_raster_witness.eligible_reader` and the existing Bunt
session helper. The complete facade product is compiled and independently
verified through its existing export route; it is not the hosted raster workload
of this witness. The existing v1 red observation remains a separate check.

| Session | Ordinary fixture | Output | Absolute ticks |
| --- | --- | --- | --- |
| S0 | `dual-image0.nwgraph` | 512×512, retained image 0 | 0 |
| S1 | `dual-image1.nwgraph` | 512×512, retained image 1 | 0 |
| S2 | `mixed-return-fhd.nwgraph` | 1920×1080, ordinary linked receiver film | 0, 634587, 705096, 705097, 705098 |
| S3 | `wrong-clothing-clock-fhd.nwgraph` | 1920×1080, receiver clock control | 634587 |

These are exactly four sessions and eight readbacks, totaling 207,454,208 raw
bytes. The two selected producers contain 108 triangles; the receivers contain
two source-selected fragments. S2 enters the gold v2 bank, overwrites the output
with the separate v1 red receiver for one tick, then returns to the same v2 bank
at local tick zero. The first and returning FHD buffers must be byte-identical.
All ticks are unique within each session, so each occurrence retains one raw
file without a second copy.

Preparation calls ordinary `compile_package` for the four unchanged tracked
sources with the pinned Windows DXC. It uses no source, generated shader,
digest, admission or output-extent override. The ordinary compiler retains its
existing cache behavior; this caller does not introduce a shared standalone
shader cache. Preparation belongs to the existing build role and its deadline,
and the receipt records its elapsed time and each package's compilation time
separately from native execution.

Before compilation, the caller checks the actual current revision/tree, clean
tracked native and authored inputs, every tracked file in the clothing fixture
directory, the independently reconstructed `PLAN`, and the workflow run and
attempt. The plan must select core, `windows-native-proofs` and Debris. The
mixed toolchain manifest may retain measurement updates from BuildChecks. Its
immutable pins are checked against the committed revision using strict JSON
parsing and a type-sensitive canonical JSON comparison; duplicate members and
changed pin values or types reject. Revision/tree, tracked-source, fixture and
manifest checks repeat after preparation, before native execution and after
native work. The qualified reader receipt, toolchain record, bootstrap
provenance and DXC bytes are checked and retained. The source checks reopen all six graphs, preserve the
zero-light/identity-grade controls and frozen camera, material, placement and
clock inputs, and lower each source at its own extent. Typed package records,
each shader's entry/stage/family/root, image-observer non-output equality,
linked bank reuse and the wrong-clock-only pose change are checked against
those programs. Equal generated HLSL roles must have equal compiled DXIL bytes.
The recorded HLSL and DXIL hashes are binding evidence; independent shader replay
and portable heterogeneous mip arithmetic retain their separate responsibilities.

A fresh 300-second native budget starts before input authentication, package
extraction or process launch. Setup has 20 seconds; each startup/ready has 30;
each render, readback and callback comparison has 10; each normal shutdown has
10. The shared helper reserves 15 seconds for failure cleanup, including at most
5 seconds for graceful quit before termination. The aggregate budget includes
logging and cleanup. The reader receives `--validation`, its explicit session
extent and the stock `--allow-software-adapter` path. GPU fence waits remain
5000 ms: no offline-wait argument or custom observation map is supplied. Optional
operation caps leave the helper's existing defaults and other callers unchanged.

Every RGBA32F channel must be finite, in `[0,1]`, and within `2^-23` of its nearest
UNORM8 value. All FHD alpha values must recover 255. Frozen producer interiors,
receiver color samples, centroid and bounding-box tolerances, occupancy ranges,
the complete pillarboxes and both disjoint receiver windows are checked. The
entire clothing-window raw bytes must remain unchanged from tick 0 to 634587.
The wrong-clock frame must pass its own frozen geometry, fail the gold clothing
centroid and separate from the observed gold centroid by at least 30 pixels in
Y while preserving red. An execution error or black frame never satisfies the
negative control. These uniform color interiors do not prove general mip order;
the portable `[0,0,0,255]` test and exact source-program checks cover that claim.

The callback completes all checks and retains its raw file and derived PNG
before another render command is submitted. The first failed ready, render,
identity, pixel comparison, timeout or retirement stops later frames and
sessions. Original events, stderr, statistics, the first pending raw file and
already accepted captures remain in the output directory. Cleanup or evidence
write errors cannot replace the original failure.

The existing owned Windows role supplies `PLAN`, `GITHUB_RUN_ID` and
`GITHUB_RUN_ATTEMPT`, then invokes:

```powershell
python tools/ci/debris_clothing_native.py `
  --reader-receipt "$env:RUNNER_TEMP/bunt-raster-native/receipt.json" `
  --revision $env:CI_REVISION --dxc $dxc `
  --out "$env:RUNNER_TEMP/debris-clothing-native"
```

The destination must be fresh. It contains four ordinary packages and build
reports, copied reader/toolchain/bootstrap provenance, `receipt.json`, and the
four session directories with raw captures, PNGs, statistics, events and stderr.
The command fails on non-Windows before compilation or launching a reader.
Portable tests use explicitly synthetic comparator images, non-DXIL structural
models and protocol-only pipes; they do not establish native pixels, physical
parity, product appearance or GPU performance.


## Static mesh and procedural image consumer (v3)

`nw.render.retained_passes@3.0.0` consumes one initialization/logical
`nw.mesh.assembly@2.0.0` on `mesh` and one initialization/logical
`nw.texture.channels15@2.0.0` on `texture`. Its frame/GPU output connects to
ordinary `nw.render.present@1.0.0`. This closed four-node graph has no auxiliary
ports, fragment motion, retained graphics producer or uploaded final pixels
or vertices. Both geometry and image are generated during GPU initialization.
The [RDL3 contract](nwp-format-v1.md#static-procedural-image-ownership-rdl3)
owns separate resources, roots and shader families; v1/v2 behavior is unchanged.

Renderer parameters are `duration_ticks`, reduced `content_aspect`, existing
Hermite `camera`, fixed directional-then-point `lights`, `grade`,
`receiver_materials`, `sampling` and `output_view`. `receiver_materials` has
version 1 and exactly one row binding `mesh` to `texture`, with its material ID
and RGB ambient. `sampling` is exactly `uv0_wrap_aniso4_v1`; `output_view` is
exactly `receiver`. The light schema omits global ambient, as in v2. The
admitted upper shadow-bias endpoint is the binary32 representation of authored
`0.001` (`0.0010000000474974513`); the next larger binary32 value rejects.
Existing v1/v2 source admission is unchanged.

The full assembly@2 primitive/placement/step grammar remains available, within
64 referenced prototypes, 2,048 placements, 48 steps per placement and 16,384
active triangles. All placements name one material/source-pass pair; the one
nonempty range covers the complete expanded mesh. Positions must be finite
and within ±128, UV0 within ±4096, and triangles nondegenerate. Each triangle
has three 32-byte vertices (position, normal, UV0) and identity uint32 indices.
The receiver uses these initialized positions directly, without a pose buffer.
Admission also checks the ordered binary32 primitive, transform and step
arithmetic used by the static initializer. It rejects intermediate overflow,
collapsed final triangles and normals below the initializer's nonzero threshold;
a later inverse scale cannot restore precision already lost on the device.
This check models subnormal results as zero. The eight-sided cylinder uses the
same fixed binary32 primitive coefficients in admission and the static shader;
runtime trigonometric approximations cannot change an authored selection mask.
Native Studio validation enforces the same exact producer operator
and version pairing stated above; the older renderer versions retain their
existing admission and shader text.

Image grammar and level-zero channels15 meaning remain unchanged. Each source
image has power-of-two dimensions 2..1024, one or two work planes, and
`width * height * branches <= 1024²`. Store15 materializes every base texel
into the opposite work bank, including vertically invariant images. Mips read
15-bit channels, round `(a+b+c+d+2)>>2`, write to the opposite bank, and pack
each completed level with `>>7`. Both axes halve until either reaches one;
a 1024×2 image therefore ends at 512×1. Old multipart packed8 mips are separate.

The sampler uses authored UV0 with independent wrap. With texel-space fine
derivatives `x` and `y`, let `a` be the longer length (x wins a tie),
`b = abs(det(x,y))/a` or zero when `a=0`, and `rho = max(1,b,a/4)`.
It takes `clamp(ceil(a/rho),1,4)` equal-weight trilinear samples along the
corresponding UV derivative, centered at `((j+.5)/n-.5)`. LOD is
`clamp(log2(rho),0,last_level)`; bilinear texel centers are `frac(uv)*size-.5`.
At most 32 packed texel loads occur per post pixel. This explicit modern
kernel adapts the source's max-four setting without asserting D3D9 driver
pixel identity. Ambient and two light passes clamp/quantize in LDR before the
existing EQUAL-depth `2 * texture * lit` post blend; alpha stays opaque.

Fine derivatives can include extrapolated helper lanes outside a covered
triangle, where a bounded vertex UV does not guarantee a finite interpolant.
The v3 sampler evaluates both derivatives before branching and checks binary32
exponent bits for the covered UV, derivatives, scaled vectors, squared lengths,
determinant, kernel intermediates and each tap coordinate. Guarded arithmetic
is `precise`, preserving exceptional results until those checks. Any nonfinite
value replaces the whole result with one bilinear sample from the last available
mip at the covered UV; only a nonfinite coordinate component becomes zero.
This also handles overflow from finite derivatives. No unsafe tap-count or
address integer conversion precedes its guard. Finite wrap coordinates pass
through `frac` before scaling, so the remaining address conversion is bounded.
The mathematical finite kernel and frozen numeric tolerances remain unchanged;
removing fusion may change v3 rounding. Historical v1/v2 shader bytes remain
unchanged. See the [reviewed arithmetic amendment](https://github.com/Bateriusz/nodewerk/issues/186#issuecomment-7612953614).

`neutral-static-lit.nwgraph`, its color edit, and `bwsquare-static-source.nwgraph`
in `fixtures/graphs/channels15/` are ordinary editable consumers. The source
consumer retains Cube81 through Multiply577: six placements, 72 triangles,
authored UV0, Material310/pass0 and the exact BWSquare recipe. Its fixed camera
and light are inspection settings. Transform585/589, the complete animated
Generation 2 scene and full-film fidelity remain outside this increment.

The complete design and independent dispositions are in [#186](https://github.com/Bateriusz/nodewerk/issues/186).
The [existing channels15 native caller](ci/channels15-native.md) retains four
Stage A captures and adds neutral original/hot-edit, cold-edit and source
Stage B captures within its unchanged shared deadline. Portable registry,
source, export, wire and scalar controls do not establish native pixels;
qualification and any later physical/fidelity acceptance retain their own evidence.
