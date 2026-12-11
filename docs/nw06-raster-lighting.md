# Static directional and point raster lighting

The opt-in [raster v3 RGB filter](nw06-raster-spatial.md) retains the light
contracts described here and adds a frame-local branch after raster shading.

`nw.render.raster_passes@2.0.0` accepts one static point light, one static
directional light, or their mixture. The existing procedural box/subdivision,
scene transforms, camera, ordered materials and projected-material tracks
remain the source. This capability follows the
[NW-44 reviewed raster-lighting design and readiness](https://github.com/Bateriusz/nodewerk/issues/131#issuecomment-7612230472).

## Authoring

Connect a light to `light`. To combine the two classes, connect the other class
to optional `light_aux`. Port order does not change the result. Duplicate point
or directional classes fail source admission. A directional-only graph needs
no dummy point and has no point-distance guard.

| Operator | Parameters |
| --- | --- |
| `nw.light.point@1.0.0` | Existing position, diffuse, ambient, range, amplitude and constant attenuation |
| `nw.light.directional@2.0.0` | Required world-emission `direction`, diffuse `color`, `ambient`, and `amplitude` |

Direction points **from the light toward the scene**. For a face with normal
`(0,0,-1)`, direction `(0,0,1)` lights that face. The compiler normalizes finite
packed binary32 components by dividing by their maximum magnitude before
forming the length. Those intermediate operations use binary64; only the
final normalized components round to binary32. Zero vectors and
representable subnormal source components are rejected. Values that round
to zero use the existing packed source rule;
derived underflow components become canonical positive zero. Diffuse and
ambient channels are in `[0,1]`, amplitude in `[0,4]`.

Directional v2 accepts the native reader's ASCII decimal or hexadecimal
numeric spellings, including signed values and exponents. Vector components
may use commas; the scalar amplitude must remain one complete numeric token.
Underscores, Unicode digits and a scalar trailing comma are rejected before
conversion, consistently in Studio, Python validation and the native reader.
The legacy operators keep their existing token rules.

The directional term has no translation, range or attenuation. Ambient remains
when diffuse faces away. Each material's color is its emission plus the point
and directional terms, saturated once after addition. The current point
distance/range behavior, texture sampling, depth, pass blending and late color
stay the same. This route does not implement direction animation, specular,
shadows or optional ray-tracing behavior.

The existing `nw.light.directional@1.0.0` keeps its older instanced-renderer
contract. It cannot supply the v2 raster directional input. Conversely, v2
cannot be passed to the old instanced renderer and have its ambient/amplitude
silently ignored. Point-only `nw.render.raster_passes@1.0.0` remains unchanged.

## Small editable examples

The [fixture folder](../fixtures/nw06/raster-lighting/README.md) contains ordinary
64x48 graphs for point-only, directional-only, mixed and reversed direction,
plus the source-selected room/control pair. They use the normal Studio and
CLI export route. Edit `directional.direction` or `directional.ambient`, save,
reopen and compile; restoring the parameter restores the canonical source
identity. The fixture name is not a special compiler/runtime selector.

The source room's common parent transform also changes its point position.
That authored correction is applied to both new room fixtures, separately
from the new directional operator. The original R1 lighting increment left
the production room unchanged and delivered nonshipping fixtures.

The separate [2026-12-11 promotion in #194](https://github.com/Bateriusz/nodewerk/issues/194)
adopts the exact Full HD `source-room-linked.nwgraph` bytes at the existing
`samples/candytron/start004.nwgraph` path. Its live source guards are separate
from the retained old point-only projection fixture and legacy shader/digest
baselines. The historical source authority, master, other children and marker
score remain unchanged. The existing 22 lighting and 23 projection observations
and ordinary release checks qualify their respective source-specific claims.
The fixtures remain nonshipping references; this promotion adds no catalog
delivery and does not establish full Candytron or physical acceptance.

## Execution and evidence

The compiler emits the additional constant-direction lighting expression into
the existing vertex stage. No additional GPU buffer, root parameter, shader
stage, dispatch, draw or runtime opcode is needed. Old point-only generated
shader roles remain byte-identical. Actual native execution and independent
source/package proof retain their own required validation; successful source
parsing or shader generation is not native image evidence.

The bounded native comparison is owned by the existing Bunt raster command.
Its implementation/actual result is recorded in the PR and
[native contract](ci/bunt-raster-native.md). Physical playback, source-film
fidelity, actor geometry, complete effects, font and music remain separate.
