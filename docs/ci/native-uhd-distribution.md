# Native UHD distribution: bounded NFS1 raster extension

Status: independently approved design amendment; implementation under
qualification. Final exact-head reviews, hosted integration and owner adoption
remain required.
Parent design: [workflow separation](workflow-separation.md).
Source inspected: `7577edffcc455b11826f9ccaf5b4a344cf113f13`.

Independent Astra and Sol design reviews approved proposal SHA-256
`d7816bef1ed0b95542a4edda9fdad618b558746454917186254eef60dce6ee97`.
The coordinator recorded PROCEED after resolving the intermediate-package,
initialization, clock and independent specialization-flag findings. This hash
identifies that approved proposal, before this status record was added.

The existing `windows-film` integration job owns the actual Windows smoke:
ordinary pinned-DXC exports of one stateless and one sampled-History UHD
source, ordinary player linking and the CPU-only C++ capability checker.
It does not invoke generated players or initialize graphics. `ci-verdict`
downloads the exact current-attempt immutable artifact and checks its
independently transferred receipt hash before source/package/PE verification
on Linux. This work runs in explicit integration with film scope, not PR Build
or historical artifact redelivery. Real postmerge production still owns the
complete catalog and three-resolution downloads.

## Why the amendment is necessary

The requested production download contains true FHD, QHD and UHD for every
registered demo. The existing native projection correctly admits FHD and QHD,
but its UHD admission fails: one RGBA32F 3840 x 2160 surface requires
132,710,400 bytes, exceeding the ordinary 67,108,864-byte NWP buffer ceiling.
The failure is reproduced by the three native UHD projection cases in
`tests/test_ci_production_distribution.py`. The existing whole-film exception
does not apply to a native NFS1 graph. Hotel Corridor also needs sampled
History and particles, which cannot be replaced by a composition leaf.

The solution is a narrow, independently validated native raster exception.
It uses the current NWP format, resource records, typed dimensions, NFS1 scene
data and existing instructions. It introduces no opcode, package-version bump,
resampling, visual-content change, blanket increase of `MAX_BUFFER_BYTES`, or
relaxation of historical FHD qualification.

## Explicit source projection

Extend the existing `nw13_production.write_native_variant` with an optional
keyword `max_surface_bytes=None`. Its default remains unchanged. For the new
UHD shipping role the distributor passes exactly `132710400`, which adds or
replaces only `rendering.resource_budget.max_surface_bytes` in the projected
graph, alongside the existing width, height, work-profile and output-dimension
projection. The optional value is admitted only for `(3840, 2160)`,
`production-v1` and that exact byte value. Other budgets remain authored values.

Original tracked graphs/JSON and regenerated derived graphs remain unchanged
and packaged. The projection receipt explicitly records the resource-budget
change. The independent verifier regenerates the source authority, repeats
the exact projection and re-lowers every output profile. FHD and QHD keep the
default helper call and historical bounds. For derived sources, regenerate
the graph from the exact tracked JSON closure before applying this projection.

`film_resources.admit` may lift only its RGBA32F surface admission for this
explicit, exact UHD case. All existing scene-byte, prepared-byte, work,
samples, particle, acceleration and dispatch limits continue to apply.
Authoring an arbitrary large extent or resource budget does not enroll it.

## Internal lowering before the first binary package

The public native-UHD predicate below applies to **completed player packages**.
It must not also admit the compiler's temporary shader-only program. Today
`nw03_compiler.compile_package` builds, encodes, validates and publishes that
temporary program before the ordinary exporter assembles the final native
resources and frame stream. Its constant buffer is 64 bytes rather than the
final stateless 256 bytes, and its frame stream lacks the final export's output
barriers. `nw13_history.build_stateful_package` also compiles and decodes a
temporary FilmSample/FilmFeedback program before creating its History views,
roots and exact sampled schedule. Neither intermediate meets the final proof.

Use a private typed lowering path for the exact opted-in UHD source, before
any intermediate NWP encoding or decoding. Do not whitelist these temporary
binary shapes, add a public decoder bypass, or weaken the final predicate.
The concrete internal interface is:

```python
_compile_native_uhd_model(
    document, *, semantic_digest, generated_shaders_override=None,
    dxc_executable, cache_dir, optimization="O2"
) -> _NativeUhdCompilation
```

`_NativeUhdCompilation` holds the in-memory base model, typed shader/report
rows, source identity, actual pinned compiler identity, cache observations and
film workload. It carries no encoded package, package-success claim, output
path, report path or development-sidecar path. Its temporary files may contain
HLSL and compiled DXIL, never an intermediate `.nwp`. Reuse a private common
lowering/compilation worker extracted from the existing compiler pipeline;
do not copy shader generation or introduce a second cache/provenance route.
The existing public `compile_package` keeps its current signature and
encode/validate/leakage/atomic-publication tail using that worker. It has no
`skip_validation` or model-only switch exposed through the public API or CLI.

The private UHD entry admits only the exact explicit source projection from
the previous section: one Common `production-v1` native film at 3840 x 2160,
the specified surface budget, no composition, no reconstruction or optional
package profile, real canonical source identity and pinned release DXC. It
reuses the existing source-authoritative validation of generated shader
overrides, exact entry/group/dispatch checks, native admission, real DXIL
validation, cache identity and compiler fingerprints. In particular, History
overrides must equal the independently generated sampled shader sources;
being a Python caller is not sufficient admission. It does not expose a flag
to disable shader or source validation.

The only two consumers are the current final assemblers:

1. For the opted-in UHD branch in `nw05_export._compile_profile_package`, use
   the typed base model and shader rows as input to the existing
   `_build_graph_derived_package`. Then finish the existing quantization and
   capability assembly. Encode and validate only the resulting complete
   stateless package, with its normal resources, barriers and present stream.
2. For the opted-in UHD branch in `nw13_history.build_stateful_package`, use
   the typed base model in place of `compile_package` plus `decode_package`.
   Keep the existing construction of scene/prepared data, two root signatures,
   sampled surface views, History record and exact frame stream. Validate the
   completed stateful model before it is returned. Its eventual binary and
   the final audio-bearing export still undergo full encode/decode validation.

The internal object provides a final-report operation taking the completed
model. That operation first performs the normal full model/binary validation
and release-leakage check, then uses the existing report builder with the
actual final package bytes and profile fingerprint. Temporary shader rows may
be passed to the assembler before then, but no invented empty-package hash,
successful package receipt or serialized intermediate is emitted. The usual
audio attachment remains followed by final binary validation in the exporter.

FHD, QHD, non-film and every non-opted-in caller retain the existing binary
compile/decode path and validation behavior. A direct `nodewerkc
compile-package` call must not publish the temporary UHD shape; callers that
need a runnable use ordinary export. The distributor's independent re-lowering
uses the same final-assembler branches and continues to compare the complete
final package rather than accepting a compiler intermediate as its oracle.

## NWP resource identities and final proof

The ordinary limit remains 64 MiB. The native exception has one larger surface
size, `16 * 3840 * 2160 = 132710400`. FHD/QHD continue through existing rules.
The full proof requires Common profile and its exact requirements digest, no
optional package profile, no cue/global-clock composition, exactly one typed
NFS1 scene at resource 6, unique uint initialization parameters
`nw05.present.width=3840` and `nw05.present.height=2160`, and the ordinary
bounded integer film clock. The release state and all normal NWP validation
remain required. For stateless films the existing `time` uint parameter and
the independently validated NFS1 camera-shot span supply that clock bound;
do not require a new `nw13.film.duration_ticks` parameter from this path.
Sampled History retains its existing duration parameter, which must agree
with the validated NFS1 final camera-shot endpoint.

Only these identities may exceed 64 MiB:

| Resource | Name | Format | Usage | Slot | Extent-sized bytes | Native role |
| --- | --- | --- | --- | --- | --- | --- |
| 2 | `output` | `DXGI_FORMAT_R32_UINT` | UAV | 0 | 132710400 | Stateless output or sampled producer |
| 3 | `film_previous` | `DXGI_FORMAT_R32_UINT` | SRV | 2 | 132710400 | Sampled History only |
| 4 | `film_current` | `DXGI_FORMAT_R32_UINT` | SRV | 1 | 132710400 | Sampled History only |
| 5 | `output` | `DXGI_FORMAT_R32G32B32A32_FLOAT` | UAV | 0 | 132710400 | Sampled presentation only |

All are buffers in space 0, family `compute.math_noise`, with zero flags and
the ordinary neutral buffer descriptor dimensions/stride. Exact size equality
is required; neither a larger allocation nor a smaller allocation qualifies.
Stateless resource IDs are exactly `{1,2,6,7}`; sampled resource IDs are exactly
`{1,2,3,4,5,6,7}`. Resource 1 retains the existing ABI constant-buffer size
(256 bytes stateless, 64 bytes sampled). Resource 6 is the immutable NFS1 SRV
with the exact scene payload length. Resource 7 is `film_prepared`, UINT UAV,
slot 1, with the exact existing NFS1 prepared-layout size and its **unchanged
64 MiB ceiling**. No texture, unrelated buffer, prepared allocation, screen
post-processing scratch or serialized data limit is enlarged by this rule.

Reuse the current prepared/refit/particle layout decoders and root/binding
checks. Stateless shipping admits the current `CSMain`, `FilmPrepare`,
`FilmRefit` and optional `FilmParticles` ABI only. Its exact source-independent
frame schedule is the current native timeline/root/constant/table binding,
prepared/refit/optional particle sequence, output barrier, full-raster
dispatch, output barrier and presentation of resource 2. Every raster
dispatch is `(480,270,1)` with `(8,8,1)` shader groups. Prepared/refit/particle
dispatch dimensions are derived from NFS1, including the existing History
state multiplier, and retain the 65535 group bound. Their barriers, ordered
shader roles and root signatures remain checked. Extra unrelated resources,
root signatures, shader roles, schedules or presentation targets cannot use
the exception.

Also compare the complete initialization stream, with each resource, root and
pipeline created exactly once, in the existing order:

| Native role | Exact initialization sequence |
| --- | --- |
| Stateless | Create resources `1,2,6,7`; create root `1`; upload resources `1,6`; create pipelines in shader-ID order, all bound to root `1`. |
| Sampled | Create resources `1,2,3,4,5,6,7`; create roots `1,2`; upload resource `1`; create pipelines in shader-ID order, with only `FilmFeedback` at root `2` and all others at root `1`; upload resource `6`. |

Only the existing optional particle shader changes the pipeline list, with
its already specified ordered slot. No `init.dispatch`, extra upload,
duplicate creation, undeclared pipeline/resource/root or foreign init opcode
is allowed, even if a candidate recomputes CAP and package integrity. The
capability instruction inventory must still equal the actual validated init
and frame streams. This follows the same complete-program approach as the
existing cue proof without altering that proof's accepted initialization.

For sampled History require exactly one `nw.feedback.scene_image` record,
the existing sampled state type, `values_per_element=4`,
`element_count=3840*2160`, current resource 2, previous resource 3, empty initial
state, `rebuild-previous-sample`, `on-seek`, 120 Hz, exactly two frames in
flight and no checkpoints or unrelated recursive state. State bytes equal
the exact surface bytes. Reuse the complete existing `sampled_scene_frame`
schedule proof, including copy size, producer/feedback dispatch, tables,
barriers and presentation of resource 5. The old 64 MiB/16 element bound is
lifted only when this complete native-UHD proof succeeds; all other sampled
and recursive History retains its existing bound.

The early decoder sees CAP/resources before all typed scene data. It may
admit a **candidate** Common native-UHD capability with exact maximum buffer
size 132710400 and only the four resource identities above, using bounded
descriptor-only allocations. This is not qualification. Once the full model
is decoded, it must independently prove the complete native structure above
before the exception can authorize resource/capability limits. A forged CAP
or opcode list alone must fail. Keep the existing cue exception separate so
one exception cannot admit the other's foreign resources. All new native-UHD
candidate, final-proof and History-bound code is guarded by both
`!NW05_FROZEN_EMBEDDED_SPECIALIZATION` **and** `!NW10_COMPACT_PACKAGE`;
these are independent build flags. Frozen and compact decoders retain their
existing bounds and cannot consume this new native role. Do not modify the
existing cue exception's guard or semantics as part of this amendment.

## Memory and runtime capability

The source exporter currently uses a fixed native 512 MiB total memory
ceiling. Four UHD surfaces already occupy 530,841,600 bytes before retired
History slots and player-owned allocations. Preserve 512 MiB for all existing
calls and projections. Select an explicit conservative 2 GiB ceiling only
for the exact opted-in native-UHD graph in `profile_memory_budget`; the same
value must appear in the generated executable and manifest. This is a
bounded admission ceiling, not an allocation request or performance claim.
Unrelated renderer budgets and optional DXR acceleration budgets remain fixed.

Do not increase a reported device capability to match the package. Existing
native capability handling already asks the full package validator to prove
requirements above 64 MiB and separately compares them with the actual
queried GPU virtual-address resource bound. The runtime still queries actual
adapter allocation requirements, builds its resource/retirement plan and
checks total engine plus swap-chain/display/upload/readback ownership against
the generated memory ceiling before bulk allocation. A missing query,
insufficient device limit, allocation error or exceeded total budget fails.
Keep the portable simulated baseline at 64 MiB; use explicit larger queried
fixtures only in the new positive tests. No hardware observation is implied.

## Implementation and verification boundary

Expected code ownership is `tools/nw13_production.py`,
`tools/film_resources.py`, `tools/nwp_package.py`, `tools/nw05_export.py`,
`tools/nw03_compiler.py`, `tools/nw13_history.py`,
`src/package/nwp_format.cpp` and any necessary declared header/tests. Existing
`src/player/capability_requirements.cpp` and allocation code should need tests
or wording only unless an actual parity defect is exposed. The distributor
owns the explicit optional projection argument and receipt. Historical
qualification/physical verifiers are not broadened.

Python and C++ must accept and reject the same packages through their real
binary decoders as well as model validation. Targeted coverage must include:

* True UHD stateless and sampled-History NFS1 packages, with and without
  particles; exact FHD/QHD behavior and current fixture baselines remain.
* Exercise both actual ordinary-export caller chains through the first UHD
  compile, final assembly and binary round trip. Assert the typed UHD branch
  never calls the public binary compiler/decoder for an intermediate, never
  writes an intermediate `.nwp`, and only emits its package report after full
  final validation. Public serialization of the 64-byte-constant-buffer
  stateless intermediate and incomplete sampled intermediate must fail; raw
  integrity-recomputed versions must fail in both Python and C++ decoders.
* Reject attempts to use the private lowering entry with non-UHD or unopted
  sources, foreign shader overrides, test source identity, unpinned compiler,
  composition/reconstruction or optional-profile settings. Verify existing
  default compiler/export/History caller behavior and byte baselines survive
  the shared lowering-worker extraction.
* All seven enrolled native productions admit their projected UHD source
  without disabling any original work, prepared, scene or particle budget.
  Catalog tests compare the planned IDs to the current source registries and
  non-fixture sample filter, rather than hardcoding eight total targets: a
  legitimate public sample enrollment must not break production planning.
* Oversized and undersized surfaces; a foreign ID/name/format/usage/slot/space/
  family/flag; a large unrelated or prepared buffer; non-UHD dimensions;
  missing/duplicate dimensions; mismatched NFS1 length; forged capability and
  cue/native cross-contamination.
* Changed raster/preparation/refit/particle dispatch, missing barriers,
  foreign shader/root/presentation role, malformed History, wrong state size,
  third frame slot, checkpoint or extra state.
* Recomputed-CAP mutations of initialization: `init.dispatch`, extra upload,
  duplicate/reordered creates and foreign roots or pipelines. Stateless
  positive coverage without a duration parameter, and rejection of a
  malformed NFS1 camera span or sampled-duration disagreement.
* Serialized byte/header/descriptor mutations with recomputed integrity,
  proving both decoders reject before allocation. Execute rejection through
  real decoder builds with frozen-only, compact-only and combined flags;
  checking preprocessor text or frozen behavior alone is insufficient. Keep
  existing cue positive/negative decoder cases in the focused parity suite.
* Native capability tests for missing query, an actual queried limit below
  132710400 and a sufficient queried limit; total-memory rejection remains
  tested separately from maximum single-resource capability.
* Distributor tests for exact optional projection and resource-budget receipt,
  independently regenerated UHD graph, full typed NWP re-lowering, retained
  Common/Fallback and DXR A/B identities, all three resolution directories,
  and rejection of missing/tampered/foreign package and PE evidence.

Portable fixtures are structural evidence only. Hosted Windows compilation
must exercise the real compiler, codec and player configuration before this
amendment is considered implemented. Final adoption still requires the
owner's integration decision and inspection of the first real postmerge
current-main downloads. Rendered-frame and hardware acceptance remain separate.

## Matched decoder-cost control amendment

Independent Astra and Sol design reviews approved this control on 2026-12-10;
the coordinator recorded PROCEED before implementation. Native UHD introduces
an additional difference between the ordinary and compact templates: the
ordinary reader contains the complete native UHD proof and the compact reader
excludes it. Comparing those two shipping templates no longer isolates decoder
cost, even if the resulting difference happens to be positive.

| Template role | Compact decoder | Native UHD reader |
| --- | --- | --- |
| Ordinary shipping, canonical fallback and its linker control | OFF | ON |
| Decoder-cost OFF control only | OFF | OFF |
| Actual compact template and decoder-cost ON measurement | ON | OFF |

`NW13_NATIVE_UHD_READER` defaults to ON in CMake and direct C++ compilation.
Its effective permission additionally requires both frozen and compact flags
to be OFF. Setting it ON never enables UHD in either specialized reader.
Apply the option to every native-UHD descriptor, capacity, final proof and
History guard. OFF retains the ordinary bounds; it does not change the wire
format or create another admissible oversized package shape. Specialized
exports inherit the template option and reject native UHD when it is OFF.
The authenticated ordinary shared-template contract continues to require ON.

The existing authoring integration owner builds one additional ordinary
decoder-OFF control with native UHD OFF, before modifying `_LINK_`. Only the
ledger's decoder-OFF input uses it. Canonical fallback and the exact final
versus no-elimination linker comparison keep their original shipping roles.
Before calculating decoder cost, verify actual CMake cache configuration,
matching release/compiler/linker settings and pinned tool identities; only the
compact toggle may differ. Reject missing or mismatched scope even when the
size delta is positive. Retain the matched scope and both PE identities in the
current measurement, including an archived failed runtime attempt. Existing
payload identity, imports, mitigations, LTCG and positive qualified-size
requirements remain. Historical v1 reports are not rewritten.

Exercise real ordinary, UHD-disabled ordinary, compact, frozen and combined
C++ readers: ordinary accepts the bounded native UHD fixtures; all disabled
or specialized readers reject them, including explicit UHD ON with compact.
The disabled ordinary reader must still accept ordinary FHD. Verify exporter
configuration inheritance, unmatched positive-size controls and missing or
foreign tool evidence. The actual Windows matched measurement remains a
hosted integration requirement.

Older supported exact-source delivery rebuilds use their own implementation,
which predates both the new option and the optional diagnostic helper. Detect
the available option in the checked-out build configuration and preserve the
original command path when it is absent. Never substitute newer source bytes
into a historical rebuild or bypass its ledger/schema commands.

The failed PE-ledger step in [run 48554576284](https://github.com/Bateriusz/nodewerk/actions/runs/48554576284)
motivated this inspection, but its original first error was unavailable when
the amendment was designed. The source-level comparison defect is established;
attributing that particular hosted failure to it still requires command-level
evidence. Bounded failure capture supplies that evidence on the corrected
candidate without weakening a failed gate.

## Reconciliation with retained Debris and multipart Theta

The main integrations of #121 and #119 add authored retained RDL1 and
multipart RPT2 sources to the existing release catalog. The whole-film linker
selects each authored raster backend and passes the requested render extent.
Retained ownership exposes the already-validated camera width/height; both
readers bind those camera attachments to the CFA1/master output while keeping
producer and shadow roles at 512×512. The wire records and existing controls
for source replay, multipart tables, light faces and re-entry remain intact.

Actual Theta profile export exposed three identical fullscreen flash masks:
their separate FHD atlas is 6,220,948 bytes, but QHD and UHD would require
11,059,348 and 24,883,348 bytes. The bounded
[CFA1 storage rule](../nwp-format-v1.md#whole-film-cfa1-title-mask-storage)
shares exact prior mask allocations only for overflowing expanded atlases.
QHD then uses 3,686,548 bytes and UHD 8,294,548, both within the existing
8 MiB individual-blob bound. Fitting atlas bytes, row timing/fades, image masks,
shader behavior and the source score remain unchanged. No generic cap is raised.

Independent Astra and Sol design reviews approved these demonstrated repairs,
and the coordinator recorded [PROCEED](https://github.com/Bateriusz/nodewerk/pull/172#issuecomment-7591981549)
under the owner's existing integration authorization. Acceptance includes real
authored source closure at all three profiles, Python and compiled C++ reader
positives, a transposed retained camera bank whose isolated proof still passes,
closed atlas alias negatives and format-valid source-tamper rejection. Codec
fixtures prove structural/source behavior only. Published-head review, actual
Windows integration and post-merge production remain separately observed.

The subsequent #120 integration adds the public `nw45-stairwell` source to
the same derived catalog. Its rounded-masonry semantics and existing native
proof remain intact. Its private 160×90 observer is a separate single,
untitled SDF cue: neither public raster projection nor mask sharing admits
that extent. Both readers reject an otherwise valid retained observer bank,
while the ordinary FHD retained cue and SDF observer remain valid. Independent
design reviews and the [coordinator reconciliation decision](https://github.com/Bateriusz/nodewerk/pull/172#issuecomment-7592241749)
cover this overlap; source-backed Stairwell export and verification exercise
all three shipping profiles without replacing its existing hosted proofs.
