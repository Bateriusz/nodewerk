# `.nwgraph` Version 1 Textual Schema

The `.nwgraph` file is the authoring/compiler interchange form for NW-02. It is
parsed only by `nodewerkc`-side code (`src/graph/`). It is never linked into
`nodewerk-player`, which has no graph parser, plugin ABI, or runtime operator
interpreter.

## Grammar

```text
document      := header, profile, setting*, (node | layout)*
header        := "nwgraph", version
profile       := "profile", capability-id, requirements-digest
setting       := "setting", setting-key, value
node          := "node", node-id, operator-id, "@", semantic-version,
                 ("frequency=", frequency)?, ("residency=", residency)?
                parameter* | input* | seed?
parameter     := "param", parameter-id, value-token+
input         := "input", input-port, source-node, ".", source-port
seed          := "seed", (uint64 | seed-behavior |
                          "explicit", uint64 |
                          "node-id", node-id)
layout        := "layout", node-id, x, y, ("collapsed=true")?
frequency     := "compile-time" | "initialization" | "frame"
residency     := "logical" | "cpu" | "gpu" | "readback"
```

Quoted values use double quotes with `\\`, `\"`, `\n`, `\r`, and `\t` escapes.
Comments begin with `#` outside quoted strings. Numeric vector/matrix parameters
accept whitespace- or comma-separated components, including spaces after commas
(`param value 1, 2, 3`).

`profile` is required. A document without a `profile` directive is rejected
rather than receiving the default capability identity implicitly.

`layout` records editor-only positions. It is parsed into `EditorLayout` and is
excluded from canonical semantic bytes, semantic hashes, seed derivation, and
exported content.

## NW-06 compiler settings

The raster scene route recognizes six optional settings with explicit unsigned
32-bit types. Their absence is preserved in canonical settings and source
emission, so a graph that omits them retains its existing canonical identity.

| Setting | Accepted authored value | NW-06 value when absent |
| --- | --- | --- |
| `nw06_ticks_per_second` | `48000` | `48000` |
| `nw06_output_width` | integer from `2` through `8192` | resolved from the retained graph |
| `nw06_output_height` | integer from `2` through `8192` | resolved from the retained graph |
| `nw06_frames_in_flight` | `2` | `2` |
| `nw06_frame_step_numerator` | integer from `1` through `4294967295` | `1` |
| `nw06_frame_step_denominator` | integer from `1` through `4294967295` | `1` |

Width and height must be authored together or both omitted. The rational
numerator and denominator are independent optional fields and remain exactly
as authored after decimal normalization; `800/2` and `400/1` have different
semantic identities. No fraction reduction or floating-point conversion takes
place. The source contract and the effective raster size are checked before
shader compilation or output publication. See
[the raster route contract](nw06-procedural-scene.md#source-settings-and-ordinary-export)
for resolution precedence and the fixed two-frame export contract.

Each occurrence is checked before it can replace an earlier setting. A valid
duplicate uses the last value; an invalid occurrence followed by a valid one
still rejects the document at the invalid line. The native decoded token must
contain ASCII digits only, without signs, decimal points, or Unicode digits.
Leading zeroes are normalized before optimizer and materialized IR identity:
`0800` and `800` describe the same value. Native double-quote concatenation and
two-digit `\xHH` escapes are decoded first, so `8"00"` and
`"\x38\x30\x30"` also denote `800`. Unterminated quotes and non-ASCII token
separators are rejected. The same six bounds apply to programmatic documents;
this is an explicit field list, not acceptance of arbitrary `nw06_*` keys.
Physical source lines end only at LF, matching the native reader. CRLF remains
valid, and CR, vertical tab and form feed can separate tokens within a physical
line. Unicode line separators cannot terminate a value or comment or introduce
another setting. Public validation reads the original UTF-8 bytes without
universal-newline conversion, and diagnostic line numbers count physical LFs.

Studio binds canonical evaluation to the current document model. It retains
the original source bytes when that model is unchanged and emits its current
semantic source after a programmatic edit. Saving reparses the actual saved
bytes, so source diagnostic lines refer to the current file. The source writer
preserves omitted residency on unchanged Noise2D and torus recipe declarations;
an explicit residency or residency edit is emitted as authored. This retains
the established Python IR defaults and existing package identities.

Canonical source identity and optimized export identity are separate domains.
When the native source helper rejects a graph, Studio reports
`semantic_digest_provenance: nw02-rejected`, a noncanonical authoring
fingerprint, and the source-linked rejection diagnostics. An unavailable helper
uses the distinct `python-fallback` state; malformed helper output is an error.
Neither state is presented as canonical proof. In particular, the existing
NW-07 settings still produce native source diagnostics while the specialized
ordinary IR export route remains available; this correction adds no global
canonical-source gate to export.

## Versioning and migrations

- Schema version `1` is current.
- Schema version `0` is legacy and is **rejected** by default with
  `migration_required`.
- `nw_graph_cli migrate` and `validate --migrate` apply the explicit
  `nwgraph-v0-to-v1` migration, which adds the registered semantic operator
  version to legacy node declarations. The migration preserves an explicitly
  declared legacy residency, frequency, and seed behavior so validation can
  reject incompatible declarations; it never silently repairs authoring
  semantics. For example, an explicit legacy `seed none` is preserved and
  rejected for operators whose schemas do not allow `none`. An explicit
  `seed explicit` without a value is preserved without inventing `0`, so
  validation reports `missing_explicit_seed`.
- Programmatic `GraphDocument` nodes preserve non-default frequency, seed
  behavior, and residency during migration; preserved non-primary residency is
  emitted and validated as an explicit declaration. Callers must set the
  corresponding declaration flag when an explicit value happens to equal the
  `NodeDefinition` default (for example `seed none` or `residency=cpu` on a
  GPU-primary operator).
- Unknown future schema versions are rejected with `unknown_schema_version`.
- Unknown operator ids and unknown operator versions are rejected. Operator
  semantic changes require a new semantic version; operator contract hashes
  include the version and every port/parameter/resource/lowering declaration.

## Frequency and residency

Frequency ordering is `compile-time` < `initialization` < `history` < `frame`.
A consumer may not run earlier than any producer (`frequency_transition`).

`frequency=history` introduces NW-09 temporal state only when the node also
carries an explicit `history` declaration:

```text
node particles nw.particles.system@1.0.0 frequency=history residency=gpu
  history state-type nw.particles.v1 initial "mode=seeded;count=12;seed=424242" reset on-loop step-rate 120
```

The declaration contains exactly the semantic state type, initial value, reset
policy (`on-loop`, `on-seek`, `never`, or `manual`), and fixed step rate. NW-09
requires 120 Hz: at the authoritative 48,000 timeline ticks/second, every
simulation tick is exactly 400 timeline ticks.

The previous-tick value is an **external scheduler input**. A History node's
own recurrence is not an ordinary graph edge, and authoring an explicit
`previous` edge is rejected as an ordinary cycle. Only
`nw.particles.system` and `nw.feedback.image` expose History schemas. A bare
`frequency=history` declaration without a History schema is rejected with
`history_not_supported`, preserving the pre-NW-09 diagnostic. A declaration on
a non-history node is rejected with `invalid_history_declaration`. The state
type is bound to the operator (`nw.particles.system` requires
`nw.particles.v1`; `nw.feedback.image` requires `nw.feedback.image.v1`), and
unknown History fields are rejected by both readers. The declared initial value
is semantic content: `mode=zero` is a real zero state, and the seeded particle
and feedback layouts are packed as float32 with five values per particle or
four values per feedback element.
Initial values may be `;`-separated key/value fields, a JSON object, or a JSON
numeric array. The authoring reader, C++ CPU oracle, exporter, and packaged
shader path all consume the same declaration rather than substituting node
parameter defaults for an explicit initial value.

Temporal state is never treated as a pure cached output. History nodes
participate in the semantic node identity, but their values are not memoized
as frame-independent constants; every fixed simulation tick is evaluated in
order and committed atomically when the tick completes.

Residency conversions are explicit. Render images are produced in `gpu`
residency. CPU readback requires `nw.residency.gpu_to_cpu` or
`nw.readback.scalar`; a direct GPU-to-CPU connection is `implicit_readback`.
Logical recipes require an explicit upload (`nw.residency.upload_*`); a direct
logical-to-GPU connection is `implicit_upload`.

## Shader expressions

`nw.shader.expr` accepts only identifiers and functions declared in the
operator's `shader_operations` whitelist. Numeric literals, swizzles (`.x`,
`.xyzw`, `.rgba`), parentheses, commas, and arithmetic composition operators are
syntax, not implicitly declared operations. Unknown function calls or
identifiers fail with `invalid_expression` and identify the node and
`expression` parameter. CPU-composed ShaderExpr values use ordinary decimal
literals, never hexadecimal floating-point spelling, so generated composition
text remains valid expression/HLSL syntax.

The expression parser checks the supported grammar rather than only token
membership: unbalanced grouping, empty calls, missing argument separators,
trailing input, and calls with the wrong number of arguments (for example
`sin()` or `vec4(1, 2)`) are rejected. Numeric literals must parse to finite
IEEE-754 values; a literal such as `1e999` is rejected with
`invalid_expression`.

## Canonical semantic identity

Semantic identity is SHA-256 over length-prefixed, type-tagged canonical fields:

- schema version,
- capability-profile id and canonical requirements digest,
- compiler settings,
- quantization policy (recorded separately from full-precision authoring
  values), and
- sorted structural node hashes.

Each structural node hash covers the stable operator id, semantic version,
frequency, operator contract hash, seed behavior, canonical parameters, and
sorted upstream structural hashes with their source ports. Node ids are not
included unless a node explicitly uses `seed node-id <node-id>`. Editor layout is
never included.

Canonical floating-point fields are finite IEEE-754 doubles, treat `-0.0` as
`+0.0`, and are encoded as big-endian bit patterns. Struct padding and raw
parameter memory are never hashed.

The common capability-profile identity is:

```text
nw.common.d3d12.fl12_0.sm6_0.v1
sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a
```

Observed GPU model, generation, marketing name, adapter description, and PCI
identifiers are metadata only. They are never inputs to target-profile
selection, semantic hashes, seed derivation, or compiler acceptance.

## CPU reference evaluation and caching

`GraphEvaluator` executes a deterministic topological order and memoizes each
node's typed multi-output values. Cache keys include an effective evaluation
identity that composes the node's structural semantic identity, declared
upstream effective identities, and any graph-wide or explicit-node-id seed
identity, plus the frequency domain and frame/seed context. Missing and corrupt
entries are cache misses.
`ApplyInputChange` invalidates only the changed node and its transitive
dependent closure. `GraphEvaluator::UpdateSnapshot` rebinds to a new immutable
snapshot and recomputes effective evaluation identities, so a producer whose
output changes only because a graph-wide seed changed invalidates its consumers
even when its structural hash is unchanged. Changed nodes and their dependent
closure are invalidated; unrelated entries remain reusable. Evaluation failures
return diagnostics and never publish a replacement snapshot.

Before a node result is cached, the evaluator checks the declared output
contract: every schema output port must be present, with the declared logical
type, residency, and vector/matrix component dimension. Missing, extra, or
incompatible callback outputs are evaluation failures, so an incomplete
callback result cannot be cached or published by `AuthoringSession`.

Curve values carry their declared `linear` or `step` interpolation mode, and
`nw.curve.sample` honors that mode. Texture resource bounds are enforced against
the selected format's bytes-per-element as well as width/height limits; buffer
and mesh recipes enforce their declared byte/vertex/index descriptors.

`nw.curve.keyframes` requires non-empty `keys` entries of the form
`<time>:<value>` with finite numeric time and value. Malformed or non-finite
keyframes fail validation with a `keys`-port diagnostic instead of being
silently dropped. `nw.control.seed` preserves an explicit seed value directly in
its evaluated scalar output; graph-derived seeds retain their deterministic
normalized range.

Parameters declared with `NormalizationRule::Clamp01` (currently material
metallic/specular and shader mix factor) are clamped to `[0, 1]` during
authoring normalization and evaluation. Non-finite values are never clamped;
they remain finite-validation failures (`non_finite_parameter`). GPU-pass
resource ports and image passthrough operations carry bounded render-target
descriptors.

`AuthoringSession::ApplyEdit` validates a complete new document before replacing
the last valid immutable `GraphSnapshot`; invalid edits leave that snapshot and
its editor layout untouched. The session also runs the CPU reference evaluator
on the candidate before publishing, so a graph that validates structurally but
fails evaluation (for example non-finite arithmetic or a missing extension
implementation) cannot replace the last valid snapshot. Snapshots are owned by
shared immutable handles, so evaluators constructed before an edit continue to
observe the exact old snapshot.

## Authoring extension implementations

An `ExtensionRegistration` may register both operator schemas and
`OperatorImplementation` callbacks. Registration is atomic: duplicate ids,
missing callbacks, or implementations without a matching schema reject the
whole extension before any schema is published. Every schema declared by an
extension must have a matching callback (from the same registration or an
existing in-process authoring registration). `ValidateGraphDocument` and
`AcceptGraphForCompilation` reject nodes whose complete operator id/version pair
has no authoring implementation. The callback registry is an in-process
authoring/compiler facility only. It is not a player plugin ABI and does not
introduce a graph parser or operator interpreter into the player.

Evaluation dispatches registered callbacks by the complete operator id and
semantic version before consulting built-in reference implementations. A new
version of a built-in operator id therefore runs its registered behavior rather
than the built-in version's body. An existing id/version pair, including every
built-in operator version, cannot be replaced by an implementation-only
registration; attempts are rejected so previously validated snapshots keep the
semantics captured by their semantic digest.

Programmatic parameter values are shape-checked before any component traversal:
`vec2`, `vec3`, `vec4`/`color`, and `mat4` require exactly 2, 3, 4, and 16
components respectively, and non-vector parameters require zero components.
Malformed component counts are `invalid_parameter_value` diagnostics and can
never index past the 16-element storage.
