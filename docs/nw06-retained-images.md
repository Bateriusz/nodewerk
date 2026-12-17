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
pairs existing v2 mesh/image recipes with its v3 renderer. The
[v5 affine consumer](#finite-affine-motion-for-the-source15-consumer-v5)
adds an explicit affine v2 recipe to that mesh/image pair. Assembly, fragments and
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

### Geometry data storage (renderer v8)

`nw.render.retained_passes@8.0.0` has the same inputs and artist parameters as
the version-2 renderer. Its owned assemblies, fragment recipes and
`render_once` images remain at `@2.0.0`. Select version 8 on the renderer to
store source-derived procedural geometry records in immutable buffers and
generate the geometry with small shared INIT kernels. The ordinary editable
source still defines the complete geometry; no final mesh is baked into the
package. Source version 7 is reserved for the separate two-group renderer.

The operator preserves RDL2 draw ownership, camera and material behavior,
receiver-local random sequences and animation clocks. Its buffers retain
source-live topology and authored transform/step records, including original
cylinder face ordinals and signed-zero representatives. Existing source
versions keep their original representation. Selection is explicit and does
not depend on source size, adapter vendor or a compilation failure.

Use the ordinary Studio save/reopen, source compiler and linked-film export.
An actual renderer-version edit changes the child source identity and its
linked package receipts. A recipe-data edit reruns the affected geometry
initialization even when the shared shader's code remains identical. The
normal per-role and aggregate package limits still apply and report a
bounded admission error before shader/PE work when the data cannot fit.

Both readers validate the closed
[RGR1 storage and ownership contract](nwp-format-v1.md#source-selected-geometry-recipe-storage-rgr1).
The linked fingerprint and independent shipping source replay bind recipe
bytes, owner and root bindings. A successful export or structurally valid
package alone does not establish physical startup, GPU numerical agreement
or visual fidelity of the authored scene.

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

The approved NW42 R2 [sampled INIT extension](ci/nw42-sampled-init.md) appends
three ordinary 512-square sessions and four captures in this same command.
The original R3 counters, predicates and 300-second deadline remain intact;
the new `sampled_init` receipt section has its own 240-second segment. Both
must pass under the unchanged 12-minute owning step.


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

### Editable packed-15 ramp for the static consumer

The static renderer also accepts `nw.texture.ramp15@1.0.0` on its sole
`texture` input. The ramp is an initialization/logical source, without inputs
or history. Its exact owner is the closed four-node graph consisting of this
ramp, `nw.mesh.assembly@2.0.0`, `nw.render.retained_passes@3.0.0` and
`nw.render.present@1.0.0`. It cannot be shared with a second consumer or used
by a legacy or sampled producer. The ordinary authoring evaluator exposes its
logical recipe identity; the exported player generates the pixels during INIT.

All fields are required integer parameters: `width` and `height` are powers
of two from 2 through 1024; the four `low_r/g/b/a` and four `high_r/g/b/a`
fields are channel codes from 0 through 255. `origin_q15`, `step_x_q15`
and `step_y_q15` are signed coefficients bounded by ±2²⁰. At integer texel
coordinates from the top-left, clamp `origin + step_x*x + step_y*y` to
[0,32767]. Expand each input byte with `(value<<7)|(value>>1)`. If the
clamped weight is t, the channel is twice the sum of the independently
truncated high products of the low endpoint with min(32768−t,32767) and
the high endpoint with t. Alpha uses the same operation. The [Farbrausch
source gradient and Fade64](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genbitmap.cpp#L3035-L3084)
motivate this arithmetic; this node neither decodes a legacy operator nor
converts authoring angle, length, or alternate waveform modes.

A single ordinary `RetainedImageWorkCS` fills the entire first work bank.
The unchanged source15 Store and mip tail reduce 15-bit lanes before packing
and stop at the first unit axis. There are no extra frame operations, resources,
package commands or sampler changes. The neutral engine tests generate an
ordinary editable graph from the existing nonshipping static receiver; the
original Debris source comparison is separate from those tests. This does
not claim native fidelity of the complete original sky material.

### Editable packed-15 Work chain for the static consumer

An opt-in initialization/logical texture chain uses the same ramp fields as
above on `nw.texture.ramp15@2.0.0`, then one or more
`nw.texture.glow_rect15@1.0.0` or `nw.texture.tone15@1.0.0` filters.
Each filter's sole input is `source` and its result is logical TextureRecipe
`out`. In the standalone chain only the last filter connects to the static
`retained_passes@3.0.0` texture port. The same independent assembly and Present close the graph.
V2 cannot connect directly; V1 cannot connect to filters. The chain is
unshared, has no history or unused nodes, and admits at most sixteen glows
and one tone in author-specified order.

All controls are required scalars. Glow accepts centers `cx,cy` in [-4,4],
radii `rx,ry` and half-sizes `sx,sy` in [0,4], byte channels `r,g,b,a`,
`alpha` in [0,1] and `power` in [2^-16,16]. Coordinates are normalized,
nonwrapping and evaluated on the texture's integer lattice. Tone accepts
`saturation` in [0,1], `contrast` in [.125,4] and `brightness` in [0,4],
with fixed zero hue. Floating controls are ASCII decimal and lower once to
binary32. Native and compiler admission reject invalid numbers, unsupported
ports/versions and foreign owners before lowering.

The [M3-R1 math contract](https://github.com/Bateriusz/nodewerk/issues/111#issuecomment-7794505831)
pins the binary32 coverage boundaries, including the rounding of the radius
square before reciprocal and nearest-even coverage index. Derived integer
tables are emitted from the controls, not image data. Their interpolation
and packed-15 Fade64 use exact ordered integer arithmetic. Tone applies
the unbounded contrast/brightness table followed by saturation, then RGB
clamp, and preserves alpha. Keep the 15-bit result across all filters.

Export fuses the chain into one full-image Work role, then reuses the ordinary
RDL3 Store and mip tail, reducing the 15-bit values before packing.
Resource signatures, command schedule and package wire are unchanged.
The portable fixture exercises editing, ordinary source/export structure,
closed-source scalar replay and negative cases; that does not observe
actual DXIL execution, a GPU device, or original demo fidelity.

### Joining fixed-row Perlin in packed-15 Work

The joined RDL3 recipe has one `nw.texture.add15@1.0.0`; its `left` port
takes the last filter of the above ramp-v2 Work chain, and its `right`
port takes one input-free `nw.texture.perlin15@1.0.0`. Add has no parameters.
Both inputs and the Add result are initialization/logical TextureRecipe.
Both input extents must match. Only Add's `out` connects to the static
renderer's texture input. Neither producer may be shared or left dead,
and no filter is admitted after Add in this version. Standalone ramp and
Work recipes remain separate, unchanged choices.

Perlin's required integers are `width`, `height`, `frequency`, `octaves`,
`seed` (0…255) and the eight low/high RGBA bytes. Both extents are powers
of two in [2,1024]; the first octave is nonnegative, there are 1–4 octaves,
and the last octave is no greater than the smaller axis exponent and 8.
The required ASCII decimal controls lower once to binary32: `fadeoff`
and `amplitude` in [0,1], `gamma` in [.5,4]. There is no editable mode
or table input. These controls belong to the closed fixed-row owner,
not the legacy cubic, sine or absolute-noise recipes.

The [M4 numeric and ownership contract](https://github.com/Bateriusz/nodewerk/issues/111#issuecomment-7796551324)
specifies exact seed-Y permutation addressing, Q14 quintic X weights,
once-rounded signed Q16 row increments, explicit binary32 Y terms,
signed-floor octave accumulation and the split 32-bit amplitude product.
The mode-0 transfer uses the derived gamma curve and replicated endpoints
with both independently truncated Fade64 products. Add saturates all four
packed-15 channels before any packing or mip reduction. Only small
procedural coefficient tables are generated offline, up to 1,409 additional
uint words, never image pixels.

The join occupies the same one Work dispatch and existing Store/full-level
mip tail. Root, banks, runtime/FRAME commands and package wire do not change.
Portable checks cover emitted operations, exact typed ownership, Studio
save/reopen and ordinary export structure; they are not actual DXIL or GPU
evidence. The source reconstruction cutoff is the packed-15 join only:
later filters, receiver, scene and shipping are outside this capability.

## Finite affine motion for the source15 consumer (v5)

[Support #193](https://github.com/Bateriusz/nodewerk/issues/193) binds the
existing source15-lit assembly consumer to finite linear translation/rotation
tracks and an ordered affine stack. The [R2 coordinator decision](https://github.com/Bateriusz/nodewerk/issues/193#issuecomment-7615679937)
binds design SHA256
`9c6fcf18e220b3ca18fb0872ad67f76b3e42a3c9e09b812dc3ccd62534793244`.
The implementation is in [`nw06_retained_motion.py`](../tools/nw06_retained_motion.py).
Geometry and images keep their existing initialization work; vertex shaders
evaluate the small motion recipe from the ordinary integer `Tick`.


### Packed-15 Add with an editable filter suffix

An explicit `nw.texture.add15@2.0.0` uses the same parameterless,
ordered left and right ports as terminal Add v1, but its output must feed
one `nw.texture.glow_rect15@1.0.0` and then one
`nw.texture.tone15@1.0.0` before the sole static receiver. The
left still starts at Ramp v2 with at least one prefix filter (at most
15 Glows and one Tone); right is the sole, input-free Perlin v1 of equal
extent. The whole v2 path allows no shared recipes, missing or surplus
steps, history, unused nodes, or alternate owner. Native Studio and Python
verify the same exact graph shape.

Work still lowers to one existing initialization dispatch. Independent
pre-/post-Tone table ranges prevent replacing the earlier correction with
a later correction. At most sixteen padded 1,058-entry 16-bit Glow tables, two
1,025-word Tone tables and 5,636 bytes of Perlin data give 47,692 raw table
bytes. The actual emitted HLSL remains bounded by 256 KiB. Store and mip
reduction still precede 8-bit packing at each level, without new wire,
resource bindings or commands. Terminal Add v1 and legacy Work output are
unchanged. This is a reusable texture path, not admission or qualification
of a complete source scene.

### Closed source inputs

`nw.render.retained_passes@5.0.0` is frame/GPU only, with the same renderer
parameters, two inspection-light rows, one material/source-pass mesh range,
`sampling=uv0_wrap_aniso4_v1` and `output_view=receiver` as v3. It requires:

| Input | Exact producer | Lifetime and output |
| --- | --- | --- |
| `texture` | `nw.texture.channels15@2.0.0` | initialization/logical, `out` |
| `mesh` | `nw.mesh.assembly@2.0.0` | initialization/logical, `out` |
| `model_transform` | `nw.scene.affine@2.0.0` | initialization/CPU, `out:scene_table` |
| `scene_translation` (optional) | a separate `nw.scene.affine@2.0.0` | initialization/CPU, `out:scene_table` |

Every producer has no inputs. One ordinary frame/GPU `nw.render.present@1.0.0`
consumes the renderer's `image`. The graph has exactly these five or six
distinct nodes. Shared recipes, dead nodes, auxiliary ports, history and
foreign producer versions reject. Affine v2 is admitted by this explicit
consumer; its scene-table type does not widen older consumers. Native graph
validation owns versions, types, ports, lifetime and closure. The Python
compiler owns detailed JSON semantics, using the ordinary editable recipe
string and Studio save/reopen path.

### Affine v2 grammar and bounds

The affine operator has one required string parameter, `transforms`. Its JSON
contains exactly `version`, `clock` and `stages`. A small valid recipe is:

```json
{
  "version": 2,
  "clock": {"numerator": 512, "denominator": 375, "remainder": 0, "offset": 0, "span": 65536},
  "stages": [{
    "scale": [1, 1, 1],
    "rotation_turns": [0, 0, 0],
    "translation": [0, 0, 0],
    "terms": [{
      "channel": "transform.rotation",
      "interpolation": "linear",
      "phase": {"multiply": 2, "add": 0, "repeat": true},
      "gain": 1,
      "keys": [[0, [0, 0, 0]], [1, [0, 0.125, 0]]]
    }]
  }]
}
```

| Field | Admitted domain |
| --- | --- |
| Stages | 1–3, in authored order |
| Terms | 0–4 across the entire recipe |
| Keys | 2–32 per term; at most 32 rows across the recipe |
| Static `scale` | each component in `[1/8,32]`; scale is not animated |
| Base `rotation_turns` | each component in `[-16,16]` |
| Base `translation` | each component in `[-64,64]` |
| `channel` | `transform.rotation` or `transform.position` |
| `interpolation` | `linear` |
| `phase.multiply`, `phase.add` | `[0,16]` and `[-16,16]` respectively |
| `phase.repeat` | a JSON boolean |
| `gain` | `[-4,4]` |
| Key times | increasing in `[0,1]`, separated by at least `2^-16` |
| Key vectors | three components in `[-64,64]` |

All scalar inputs must be finite binary32 zero or normal values; authored
nonzero subnormals, overflow, booleans in numeric fields and duplicate,
unknown or missing object keys reject. Conservative intervals check each
authored term addition: rotation stays within 16 turns and translation within
64 units. Bounds include rounded interpolation endpoints. Keys clamp before
their first and after their last time; they need not end at one.

The per-term phase is `f32(f32(u*multiply)+add)`. Repeated phases subtract
floor, including negative inputs; other phases saturate to `[0,1]`. Linear
interpolation evaluates `a + ((phase-ta)/(tb-ta))*(b-a)` with separate binary32
operations, then applies the gain and adds the result in authored term order.
Intermediate subnormals follow the existing flush-to-zero interpretation.
There is no automatic tangent, matrix interpolation or cumulative angle unwrap.

Each stage applies scale, the existing Euler rotation in turns, then
translation about the current origin. Stages apply in list order; in column
notation two stages are `T1 R1 S1 T0 R0 S0 p`, with `R=Rz Ry Rx`. Normals
apply inverse scale followed by the same rotation at each stage and normalize
after the complete stack. UV0 is unchanged. The static initializer retains
its precise geometry admission. A sphere containing every admitted static
vertex is propagated through the model stack with outward bounds and a
`1/64` arithmetic reserve per stage; a radius above 128 rejects.

### One rational clock and a common coordinate frame

Both affine inputs must have identical normalized clock fields. The clock
uses the renderer's existing `duration_ticks`:

```text
t = min(Tick, duration_ticks)
a = t*numerator + remainder
raw = offset + a/denominator
q = min(span, raw)
u = float(q)/float(span)
```

Division before `u` is unsigned integer division. Numerator and denominator
are reduced positive integers in `1..65535`; remainder is less than the
denominator, offset lies in `0..span`, and span is a power of two in
`1..2^24`. Host checks prove every product, sum and quotient fits uint32
through the full duration. Thus every admitted `q/span` is exactly
representable. This same `u` drives the model, common translation and the
existing 2–8-key Hermite camera, preserving its time-scale semantics.

`scene_translation` admits unit scales, zero rotations and position terms
only. Its stages add to a common translation `T` bounded by 64 per component.
The renderer keeps model points and inspection lights in their common local
frame and uses `effectiveEye = cameraEye - T`. Model motion runs in both
camera and all shadow vertex roles; shadow origins remain the local authored
light positions. Inherited directional attenuation uses
`model - rotation(rotation_turns)[2]`, while point attenuation uses the local
light position. The source fixture's directional gain is zero. The nonzero
neutral directional light checks the declared local-frame calculation, not
arbitrary world-coordinate invariance of the original material.

New clock, phase, interpolation, point and camera arithmetic has explicit
`precise` ordering. Camera admission bounds each Hermite segment's equivalent
Bézier controls within `[-127,127]`, leaving its eye within 128 with the
declared finite reserve. For admitted points, camera and translation, the
binary32 difference between `(P+T)-C` and `P-(C-T)` is bounded by `2^-14`
before projection. The folded form is the declared rendering contract;
trigonometric or original-player bit identity is not promised.

### RDL5 ownership and compatibility

RDL5 uses magic `0x354c4452`, version 5, type `retained_draws_v5`, and the
families `compute.nw06.retained_init.v5`,
`graphics.nw06.retained_surface.v5` and `compute.nw06.retained_output.v5`.
Its eight-word header is `[magic,5,16,table_id,width,height,branches,0]`, where
width/height describe the procedural image. Sixteen 32-word rows follow;
the table is exactly 2,080 bytes. Row order is twelve shadows, ambient, two
lights and post MUL2, with pose zero, first instance zero and instance count
one. All typed ownership, range, family, root and stage checks remain explicit.

The allocation and command plan equal the corresponding v3 plan: 40 resources
including shared clock/output, 10 roots and no added dispatch, pose buffer or
runtime bytecode. Geometry, source15 work/mips, arguments, attenuation, pixel
and output HLSL remain byte-identical to their v3 counterparts; only camera
and shadow vertex source changes. The new family metadata does not change
historical v1/v2/repaired-v3/v4 source, package or shader bytes. Mixed
v5/v3/v4/v5 films share only clock/output aliases and reuse the exact first
bank on return. A saved recipe edit uses the normal export/reload path.

### Selected Theta motion and evidence boundary

`neutral-motion-lit.nwgraph`, `bwsquare-motion-source.nwgraph` and
`motion-lit-spec.json` in `fixtures/graphs/channels15/` are nonshipping
reference inputs. The neutral has two asymmetric boxes and two ordered model
stages, including nonuniform scale. The source preserves the exact six-cube,
72-triangle Cube81 → Transform570 → Multiply577 assembly, its authored UV0
and BWSquare recipe. It adds the traced Transform585 below Add588 and common
Transform589 above Add588, with the existing camera590 for source beats
`[48,64)`. Multiply577 retains the repeated matrix step with float32 word
`3e29fbe7` (approximately .166 turns), not an exact sixth-turn replacement.

The source clock is `{numerator:5888,denominator:1875,remainder:1370,offset:2,
span:1048576}` with duration 333,913. It maps modern 48 kHz ticks to the
selected fixed16.16 source beat phase: local tick zero has `q=2`, the last
active tick 333,912 has `q=1,048,575`, and the duration endpoint clamps to one
and resets repeated phases. It is not the original 44.1 kHz audio transport.
The frozen specification retains 66 source/clock cases and 41 interior RGB
controls, with the two-code tolerance and explicit repeat/wrap boundaries.

[Stage C of the existing native owner](ci/channels15-native.md#stage-c-five-affine-motion-captures)
defines the Windows capture gate. Source/compiler, isolated delivered-reader,
actual Linux DXC and portable numeric observations establish their stated
contracts; they do not supply a Windows pixel result or physical acceptance.
The other six Add588 branches, original complete light execution, transitions
and full 609-beat Theta fidelity remain open. This support task neither
promotes a full Generation 2 scene nor claims a physical startup fix for #191.

## Sampled materials in retained INIT producers (v4)

The [approved NW42 R2 contract](https://github.com/Bateriusz/nodewerk/issues/189)
adds procedural image consumption to retained-image production. The shared
graph, Studio, compiler, package readers, scheduler, film linker and player
use explicit new source versions. Authored source images and geometry are
generated during GPU initialization; final pixels or vertices are not uploaded
as precomputed assets. The three ordinary editable consumers are in
`fixtures/nw06/retained-sampled`.

`nw.texture.render_once@3.0.0` has these exact inputs:

| Input | Upstream source | Output and lifetime |
| --- | --- | --- |
| `mesh` | `nw.mesh.assembly@2.0.0` | `out`, initialization/logical |
| `material_texture` | `nw.texture.channels15@2.0.0` | `out`, initialization/logical |

Both sources have no inputs. The producer preserves the existing camera,
`mips=wz3_rgba15_full` and RGB-curve controls. Its `materials` JSON has version
2, at most 32 rows, and exactly one sampled row with this closed shape:

```json
{"id":15704,"kind":"sampled","state":"multiply2","texture_input":"material_texture","sampling":"uv0_clamp_aniso4_v1"}
```

The ID may be any material ID from 0 through 65535; 15704 is a source example,
not an implementation switch. Every range of that material, including distinct
`source_pass` values, consumes the same bound image. The material must own at
least one range. Missing, duplicate, unused or foreign bindings and extra
fields reject. Existing flat, checker and other ordinary palette rows retain
their earlier grammar. Opaque/cutout ranges precede sampled ranges, which
precede terminal Darken ranges. A sampled-only producer is legal and does not
acquire an implicit neutral underlay.

`nw.render.retained_passes@4.0.0` owns one or two matched retained producer and
fragment pairs, preserving the RDL2 receiver model. Each producer is explicitly
`render_once@2.0.0` (ordinary) or `render_once@3.0.0` (sampled); at least one is
sampled. Each mesh assembly and fragment producer has version 2. Auxiliary
`texture_aux` and `mesh_aux` are both present or both absent. Banks cannot share
a source node, and unreachable nodes reject. Ordinary `nw.render.present@1.0.0`
remains the output with its inherited frame/GPU lifetime; the renderer keeps
its initialization/frame frequency domain. Native and Python admission enforce exact producer IDs,
versions and output ports; compatible logical value types alone do not admit
a different producer. Receiver materials, camera, lights, clocks, output extent,
grade and output-view restrictions keep RDL2 semantics. `retained_level0`
requires 512×512 and selects an owned retained image.

### Combining one sampled image and raw geometry

Select `nw.render.retained_passes@9.0.0` to pair the version-4 renderer ports
with the version-8 raw geometry kernels. Use exactly one
`nw.texture.render_once@3.0.0` image. A second image, if present, must be
`nw.texture.render_once@2.0.0`. Either bank can own the sampled image. All
assemblies and fragment recipes retain version 2. A zero-map or two-map scene
fails validation under this selector. Version 4 still allows two mapped images.

The compiler emits the RDL4 map and draw schedule plus one private RGR1
recipe per producer and one for the combined receiver. The geometry kernels
read typed source records during INIT. Editing the map changes the sampled
program without changing those records. A geometry edit refreshes the
affected INIT data even when the geometry kernel itself is unchanged.

### Sampled draw and initialization

The sampled state is an unlit two-times multiplicative RGB blend:
`source * destination_color + destination * source_color`. Alpha preserves
the existing destination. It uses clockwise front faces/back-face culling,
an RGBA8 target, D32 depth, LESS_EQUAL testing and no depth writes. It adds no
alpha clip or lighting term. The explicit `RetainedSampledProducerPS` reads
authored UV0 and one pixel SRV at `t1`; it has no time or attenuation binding.

Each mapped bank first executes the existing channels15 source15 work, Store
and mip stages. It then generates its producer geometry, sets/clears the target
once and draws the ordered material ranges. Every row binds its owned ordinary
or sampled graphics root and required descriptors; switching roots does not
clear the target or depth buffer. After all ranges, the existing RGBA8→RGBA15
pack applies the authored RGB curve and builds the retained 512-square mip
chain. The procedural source image's mips and the final retained image's mips
are separate. Ordinary FRAME pose, shadows, ambient, light, post and output
continue to consume the resulting retained image.

The [RDL4 wire contract](nwp-format-v1.md) gives these instructions separate
v4 families and a typed `retained_draws_v4` table. Python and native readers
validate map dimensions, work capacities, exact source15 stages, descriptor
registers, material/source-pass binding, target-clear order and complete
INIT/FRAME ownership. Linked films relocate typed IDs while retaining material
and source-pass scalars. Each source closure owns one initialization bank and
reuses it when the same source returns, including mixed v4/v3/v2/v4 films.
The renderer adds no opcode, resource lifetime or general material interpreter.

### Image, sampler and geometry bounds

Images retain channels15@2 dimensions 2..1024 on power-of-two axes, one or two
branches and `width * height * branches <= 2^20`. Each branch has 1..16 rectangles
and up to four branch transforms; up to four final transforms and existing
blur limits remain. Two work banks each use `8 * width * height * branches`
bytes. Mips reduce 15-bit channels before packing, halve both axes and stop
when either axis reaches one. Separate mapped banks own separate work and
packed-image resources.

`uv0_clamp_aniso4_v1` reuses the explicit four-tap anisotropic/trilinear kernel
and guarded arithmetic described for RDL3 above, with clamp addressing.
Fine UV derivatives are evaluated before any branch. The kernel selects the
longer texel-space derivative (x on a tie), derives the minor footprint from
the determinant, uses `rho=max(1,b,a/4)`, and takes one to four centered taps
at the two neighboring mip levels. Every finite tap saturates UV to `[0,1]`
before scaling, flooring or integer conversion; integer neighbors clamp to
the level extent. This keeps even very large finite helper-derived taps within
the address conversion domain.

Covered UV, derivatives and dependent intermediate arithmetic use binary32
exponent checks and `precise` arithmetic. Any nonfinite input or intermediate,
including overflow from finite values, discards accumulated taps and returns
one bilinear sample from the last available mip at covered UV. Only nonfinite
covered coordinate components become zero. A rectangular final mip therefore
preserves its meaningful finite coordinate. Zero finite derivatives keep the
ordinary one-tap, level-zero case. Actual DXC tests check the producing
arithmetic and guarded conversions. RDL3 retains its separately reviewed wrap
behavior and generated bytes; the clamp rule is a declared modern adaptation,
not a claim about a historical driver's sample positions.

The existing bounds remain: 64 prototypes per producer, aggregate 2,048
placements, 16,384 producer triangles, 1,536 receiver fragments and 80 draw
rows. On the explicit renderer4 path, both sampled and ordinary producer banks
validate ordered binary32 geometry and UV arithmetic, intermediate nonfinite
results, final positions within ±128, UV within ±4096, nondegenerate final
triangles and usable normals. Admission treats subnormal intermediate results
as zero. The shared fixed binary32 eight-sided-cylinder basis and precise
selection arithmetic keep admitted and emitted geometry consistent. The
new-version entry preserves historical v1/v2 and amended v3 shader bytes.

### Material15704 relation and acceptance scope

The reviewed source closure is Material15704 through Store→GlowRect→Flat in
the pinned Debris carrier. The operator catalog records those four exact
Werkkzeug3 registrations as a partial many-to-many adaptation. It reuses the
RDL3 source15 generator, mip logic and finite sampler support. That dependency
was independently reviewed and verified by hosted native execution; it remains
included in this joint qualification. The source's bypassed Blur is excluded;
serialized material IDs do not establish the original allocation-dependent tie
ordering.

Neutral, source and edited fixtures preserve the small existing red peer and
receiver clocks. They exercise coplanar/occluded depth, MUL2, no depth write,
clamp sampling and an edited source recipe. The [bounded CI contract](ci/nw42-sampled-init.md)
retains the original R3 gate and adds four sampled observations through the
same Windows reader. Portable source/export/reader controls do not establish
native pixels or physical performance. This increment does not insert the
material into the shipping production master or close whole-demo fidelity.

## Independent retained light rows (source v6, wire RDL5)

`nw.render.retained_passes@6.0.0` extends the finite affine/source15 closure
with two authored light rows. The source API, including its ordinary Studio
and compiler entry points, has the same ports and finite motion bounds as v5.
Each row independently chooses `kind: "point"` or `kind: "directional"` and
requires an explicit JSON boolean `shadow`. IDs remain distinct metadata,
row order remains authored additive-pass order, and all previous numeric
bounds apply. Missing, extra or non-boolean `shadow` values reject. Earlier
source versions keep their original ordered directional/point pair and reject
the new field.

An unshadowed row specializes only that row's light pixel shader to visibility
one and omits its shadow reads. The complete existing bank still owns 40
resources, 10 roots, 16 draws and all 12 shadow passes. Point and directional
Lambert/attenuation equations, ordered LDR accumulation, source15 sampling and
post MUL2 are unchanged. Motion/common translation use the existing vertex
specialization and ordinary clock.

Source version 6 maps explicitly to the existing **RDL5** table and reader
contract. Wire version 6 remains unsupported. No package-reader, player,
resource, scheduling or allocation extension is required. Ordinary source
replay authenticates the row kinds and shadow policy through generated roles.

The [#199 R2 design](https://github.com/Bateriusz/nodewerk/issues/199#issuecomment-7617993899)
and [coordinator PROCEED](https://github.com/Bateriusz/nodewerk/issues/199#issuecomment-7618157544)
freeze three editable graphs and 48 numeric controls. The bounded native
addition is neutral A, hot edited B and cold B: all 13 existing captures stay,
for 16 captures in 10 sessions under the unchanged 360-second command with a
20-second cleanup reserve. Reload must reuse the device/resources and replay
all 25 neutral INIT dispatches with zero skips, change only light pixel roles
2027/2029, and produce byte-exact hot/cold output. The authentic two-point
source native image is deferred to source adoption; its ordinary export,
readers, source replay and numeric controls remain required. This extension
does not establish original-film fidelity, full Theta or physical acceptance.
