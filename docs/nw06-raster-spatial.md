# Frame-local RGB filtering in the raster renderer

`nw.render.raster_passes@3.0.0` adds an explicit `rgb_filter` recipe to the
ordinary procedural raster source. It preserves the rendered color, derives
a second RGB branch from that same frame, filters and grades the branch,
then adds it before the existing keyed screen layer. It follows
[#200 design R2](https://github.com/Bateriusz/nodewerk/issues/200) and is
implemented separately in [PR #202](https://github.com/Bateriusz/nodewerk/pull/202).

The operator retains v2's camera, geometry, material, scene and complementary
point/directional light contracts. The filter is reusable by any admitted
ordinary raster graph. Scene names, source hashes and source ticks do not
select compiler or runtime behavior. The old v1/v2 routes do not admit this
parameter and retain their existing generated programs. This increment does
not promote the Candytron production child or qualify original-film fidelity.

Grouped raster v4/v5/v6 also admit the unchanged optional recipe v1.
Raster v7 adds the explicitly selected pre-gain addition described below;
the previous source versions keep their existing programs and admission.

## Editable source and domain

The new version requires exactly one string value named `rgb_filter`. Its
contents must be the following closed JSON shape:

```json
{
  "version": 1,
  "pool_extent": [17, 13],
  "input_gain_code": 256,
  "passes": [
    {"offsets_q2": [[-10, 0], [-2, 0], [6, 0], [14, 0]], "weight_code": 91},
    {"offsets_q2": [[-3, 0], [3, 0], [0, -3], [0, 3]], "weight_code": 102}
  ],
  "subtract_rgb8": [11, 23, 37],
  "output_gain_code": 192
}
```

In a `.nwgraph`, this JSON is the quoted value of `param rgb_filter`; embedded
quotes are escaped by the ordinary Studio source writer. The exact v3 parameter
path uses the existing native ASCII token grammar, including adjacent quoted
fragments and `\xHH` escapes. Unicode spaces cannot replace token separators.
Missing values, extra value tokens and unknown parameters fail raw admission.
The rule is scoped to v3 and leaves earlier raster source grammar unchanged.

| Field | Authored domain |
| --- | --- |
| `version` | Integer `1` |
| `pool_extent` | Two integer dimensions in `1..8192`, with `4 * width * height <= 67108864` bytes for each RGBA8 texture, plus existing total-package limits |
| `input_gain_code`, `output_gain_code` | Integers in `0..65535`; gain is code divided by 255 |
| `passes` | Nonempty ordered list; its complete emitted program must fit existing limits |
| `offsets_q2` | Exactly four integer pairs per pass, each component in `-32768..32767`, in quarter input-pool texels |
| `weight_code` | Integer in `0..255`; weight per tap is code divided by 255, without renormalization |
| `subtract_rgb8` | Three integer channel codes in `0..255` |

All objects have exactly the declared keys. Duplicate, unknown and missing JSON
keys, booleans in integer positions, floats, nonfinite tokens and malformed
nesting are rejected. The 4096-record representation ceiling is not a promise
that 4096 passes fit: stage records and every existing package/resource limit
still apply to the complete program.

The scratch size condition is the existing Common per-resource limit. The
compiler diagnoses `rgb_filter.pool_extent` before shader emission when that
condition fails. Pools `4096x4096`, `8192x2048` and `2048x8192` meet the byte
boundary; `8192x2049` and `8192x8192` do not. This source diagnostic follows the
[reviewed capacity clarification](https://github.com/Bateriusz/nodewerk/issues/200#issuecomment-7620491579)
and does not widen the package readers or runtime allocation policy.

Native NW02 validates the operator version, ports, parameter kind and canonical
identity. It treats this string as opaque, as it does the other procedural JSON
recipes. The ordinary procedural compiler performs JSON semantic admission.
A native graph-only success therefore does not certify the recipe or export.
Studio edit/save/reopen and the package compiler exercise both authorities.
An invalid Studio edit keeps the last valid snapshot and its digest.

The [ordinary fixtures](../fixtures/nw06/raster-spatial) include neutral off,
filter A, filter B, and the selected source filter. A and B differ only in
output gain, 192 to 128. They contain editable generators and numeric recipes,
not captured or original-demo image assets. A normal package export is:

```bash
python tools/nodewerkc.py compile-package fixtures/nw06/raster-spatial/neutral-filter-a.nwgraph filter.nwp --dxc <pinned-dxc>
```

Actual Windows executable export retains the existing configured player-template
and release-toolchain prerequisites. Developer Linux package compilation is
separate evidence and does not stand in for a Windows executable.

## Exact sampling and RGB8 stores

### Grouped raster v7 and recipe v2

`nw.render.raster_passes@7.0.0` requires recipe version2 and a required
`input_add_rgb8` array of three integer codes in `0..255`, in R/G/B order.
The remaining fields and their bounds are identical to recipe v1. V7 retains
v6's generated indexed-cage primary, generated subdivided-box auxiliary,
separate scene/material chains, and two required distinct point@2 lights.
It does not add a directional-light route or another geometry consumer.

For an exact sampled code `B/D`, addition `a` and input gain `g`, the seed is
`R(min(B+a*D,255*D)*g,255*D)`. Clamp the addition before gain; there is no
extra RGB8 store between sampling, addition and gain. All later stores,
subtraction, output gain, recombination and late layers retain their order.
Moving the constant after the spatial passes is not generally equivalent:
the intervening pair stores and saturation discard information.

The ordinary source version selects the recipe grammar. Earlier versions
reject recipe2 and the new field, including an all-zero addition. V7 rejects
an omitted filter, recipe1, a missing addition, extra fields, booleans,
noninteger or nonfinite values. The native ASCII string grammar and ordinary
Studio edit/save/reopen path apply; native NW02 still treats nested JSON as
opaque and the procedural compiler owns its semantic admission.

The new seed reuses the existing two-uint32 arithmetic. With `D<=2^28`,
the temporary sum is at most `510*D<2^37`; the clamp restores `255*D`, so
gain and quantization retain their original bounds. No shader-int64 feature,
new resource, root, dispatch, wire format or player path is needed. Zero
addition emits the old seed text exactly. Existing v1 recipes keep every
generated role unchanged.

Grouped INIT uses convention `.v3`, whose ordinary hot reload replays the
complete INIT bank. Its expectation differs from the legacy v1-root neutral
gain-edit example below; v7 must not select that example's skipped-INIT
override. Source-specific scene adoption and native qualification remain
separate evidence recorded with the implementing PR.

The [v2 source tests](../tests/test_nw06_raster_prefilter_source.py) cover
ordinary Studio editing, canonical identity, linked ownership and extracted
reader/source SDKs. The [independent arithmetic vectors](../fixtures/nw06/raster-prefilter/vectors.json)
contain synthetic RGB8 arrays with frozen Fraction-derived stage hashes;
their regression test rejects nineteen incorrect order/store rules. These
portable controls make no GPU or authored-scene fidelity claim.

### Shared exact sequence

Every intermediate texel is an RGB8 integer code. For a nonnegative numerator
`n` and positive denominator `d`, the declared store is
`R(n,d) = min(255, floor((2*n+d)/(2*d)))`: nearest-half-up with saturation.
Bilinear sampling computes exact rational code values using center coordinates:

```text
sx = (x + 0.5) * input_width / output_width - 0.5 + offset_q2_x / 4
sy = (y + 0.5) * input_height / output_height - 0.5 + offset_q2_y / 4
```

Each neighboring index clamps independently to the image boundary. There is
no luminance conversion, wrapping, sampler-state dependency or edge-weight
renormalization. Seed sampling addresses the existing content rectangle,
including its integer origin. The sequence is:

1. Sample rendered content and apply input gain, then store RGB8.
2. For each pass, add weighted taps 0 and 1 and store RGB8. Add weighted taps
   2 and 3 to that stored value and store RGB8 again. These two rounding and
   clipping points are explicit even though one dispatch performs the pass.
3. After the final pass, subtract the tint per channel with a zero floor,
   apply output gain and store RGB8.
4. Resample the graded branch to content extent, add the preserved base code,
   and store RGB8. Only then convert to normalized float and apply the existing
   keyed late layer at its unchanged content-local coordinate and local tick.

Outside content, preserve the raster color. Output alpha is one. Seed and
recombination use pairs of ordinary uint32 limbs and bounded 16-bit-split
multiplication; the quantizer makes eight exact threshold comparisons. Tap
and grade intermediates fit uint32. Optional shader-int64 and floating-point
decisions at internal rounding ties are not required. Float conversion is
limited to the existing texture-code conversion, normalized emission and late
layer. The independent acceptance oracle retains its integer/rational math,
frozen boundary controls and separate output-lattice check.

## Owned resources and ordinary execution

The preserved RGBA8 raster color is the base. Two distinct single-mip,
single-slice `R8G8B8A8_UNORM` `uav_srv` textures hold the branch. They use the
authored pool extent and belong to one raster bank. They cannot alias color,
depth, output, each other or another bank. Raw scratch is
`8 * pool_width * pool_height` bytes; actual allocation size remains the
adapter's existing allocation-query result.

The added closed family `compute.nw06.raster_spatial` has one SRV/UAV root and
the finite entries `RasterSpatialSeedCS` and `RasterSpatialTapCS`, all `cs_6_0`
with groups `8x8x1`. Seed writes A; each pass alternates A and B. Each stage
binds its source and destination, issues the existing destination UAV ordering
barrier and dispatches the complete pool. The reader derives final parity
from the admitted stage list. The output family's `.v2` root adds the selected
branch SRV to the existing base SRV, time constant and output UAV.

Seed overwrites its whole pool every frame; every subsequent stage overwrites
its destination. No cross-frame input, history, CPU readback, INIT clear,
new VM opcode or generic scheduler is introduced. Existing transitions,
queue/fence handling and hot reload remain the player's responsibility.
For `P` passes the delta is two textures, four physical descriptors, one root,
`P+1` compute roles and `5*(P+1)+1` FRAME instructions. The selected five-pass
source uses 65,536 raw scratch bytes and six additional roles.

Both readers validate the exact optional suffix, descriptors, root forms,
entries, dispatch extents, barriers, alternating IDs, final parity, complete
ownership and re-entry body. An operator-version marker alone does not grant
ownership. Missing, foreign, duplicated, reordered, partially dispatched or
aliased stages are rejected. Combined `uav_srv` capability admission requires
the dimension, SRV support and typed UAV-store support. Existing plain-view
and typed-depth-view rules remain separate.

## Linking, projections and source proof

Whole-film linking relocates the existing typed references and keeps separate
child banks. Returning to the same child and effective extent reuses its bank;
the next frame's seed overwrites the scratch. The ordinary `v3 -> v2 -> v3`
sequence preserves both reader contracts and repeats the exact first body.
Parent composition and procedural audio clocks remain independent of filtering.

FHD, QHD and UHD use the existing whole-film/CFA1 projection route. Projection
changes output extent and the centered integer content rectangle; it does not
change the pool, offsets, gain, pass order, source clock or late keys. The old
standalone output-buffer limit is retained. UHD projection is not permission
to broaden a different standalone, compact, frozen or native-UHD reader.

Source proof reconstructs the complete program from saved input and verifies
each source-selected shader. A valid same-stage shader compiled with another
gain, offset, store rule or late-layer ordering remains a foreign program even
when checksum and wire ownership pass. Only existing checked bitcode identity
and compiler-attribution normalization are permitted for the pinned DXC pair.
Both shipped reader helper lists include `nw06_raster_spatial.py`; source
re-export uses the SDK's own helper closure. Missing helpers fail in an isolated
process instead of finding a developer checkout.

Portable source, real-DXC, native-reader and SDK controls establish their named
boundaries. The existing Bunt native owner retains the separate 30-frame,
19-session numerical/reload/seek witness and unchanged command deadlines.
Its frozen neutral gain edit changes only the final FRAME tap shader. The
ordinary resources, parameters, roots, INIT instructions and eight INIT shaders
remain identical, so the existing authoring runtime reuses that v1 INIT bank.
This hot reload must report exactly zero executed and eight skipped INIT
dispatches, retain resources without device recreation, and produce the same
bytes as cold B. The witness checks those package dependencies before selecting
this exact counter pair. Other consumers retain their full-replay expectation;
the runtime policy and each frame's complete spatial overwrite are unchanged.
The PR records actual hosted results, two exact-head final reviews and the
integration decision. Full-resolution native execution, physical RTX timing,
music and complete Farbrausch production equivalence retain their own gates.
