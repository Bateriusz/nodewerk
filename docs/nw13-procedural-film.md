# NW-13 Editable Procedural Film

- **Status:** implemented authoring/compiler contract; physical GPU and audio
  observations remain pending/unavailable as recorded in the evidence files.
- **Actual implementation base:**
  `1c9e1559c8d43530c7b213461c6719b6aa43ae35` (Merge PR #45: NW-12 optional
  procedural audio). The base was created after the merged NW-11 work
  (`8ade0b7`, Merge PR #44) and NW-12. See
  [`benchmarks/nw13/base.v1.json`](../benchmarks/nw13/base.v1.json) for the
  machine-readable record.
- **Planning inputs:** PR #48's pinned catalog and roadmap are planning inputs
  only. Neither the historical planning SHA nor the catalog PR head is an
  implementation base.
- **Clean-room boundary:** no Farbrausch code or asset is copied.
  `references/farbrausch/fr_public` remains the untouched, unvendored
  submodule; only clean-room review metadata lives in
  `references/operator_catalog/`.

## 1. Provenance and inherited decisions

The versioned NW-11 decisions are consumed per workload and device:

| Workload | Device tier | NW-11 versioned decision | NW-13 use |
|---|---|---|---|
| Mesh shaders | desktop Ada representative | `pending` | defer; no promotion without a matched measured workload |
| Mesh shaders | desktop Blackwell representative | `pending` | defer |
| DXR inline ray queries | desktop Ada representative | `pending` | capability-qualified optional path; common fallback remains independent |
| DXR inline ray queries | desktop Blackwell representative | `pending` | capability-qualified optional path; common fallback remains independent |

Pending is not a pass. A capability may be sufficient for an optional profile
while the adoption decision remains deferred. Eligibility is decided only from
queried capabilities; representative device names are provenance metadata.

## 2. Pinned operator catalog

[`references/operator_catalog/`](../references/operator_catalog/) contains the
499 Werkkzeug3 registrations and 370 Werkkzeug4 declarations from PR #48.
The regeneration commands check the original Git blob identities and Wz4 source path set.

```sh
python tools/operator_catalog.py check --reference-root /path/to/pinned/fr_public
python tools/operator_catalog.py generate --reference-root /path/to/pinned/fr_public
```

The regeneration check preserves declaration identity, engine/variant, types,
ports, extractable parameters, source locations, hidden/obsolete status and
extraction limits. The `kkrieger` game variant remains identifiable and
separately scoped; it is never merged into the Werkkzeug4 inventory.
`semantic-coverage.v1.json` is the many-to-many map to
`implementation-candidates.v1.json`. Every reviewed use records production
need, controls, animation, downstream and temporal requirements, proposed
realization, backend, implementation state and one of
`preserve` / `consolidate` / `replace_implementation` / `partial` / `defer` /
`omit`. Unreviewed entries are retained, and the mesh-topology, selection and
UV gaps remain explicit.

## 3. Public geometry schema

[`schemas/nw13-geometry-graph.v1.json`](../schemas/nw13-geometry-graph.v1.json)
exposes bounded signed-distance operators:

| Family | Operators |
|---|---|
| primitives | `sphere`, `box`, `cylinder`, `capsule`, `torus` |
| rigid transforms | `translate`, `rotate`, `scale` |
| solid CSG | `union`, `intersection`, `subtract`, bounded `smooth_union` |
| finite structure | `repeat` (bounded lattice counts) |
| deformation | `twist`, `bend`, seeded `displace` |

Scene composition, mesh aggregation and solid CSG are distinct:

* `nw13.geometry` evaluates solids and conservative bounds;
* `nw.mesh.torus`/mesh recipes aggregate renderable vertices and indices;
* `nw13.scene` binds stable object identities, materials, lights, parent-child
  transforms, cameras and tracks.

`tools/nw13_geometry.py` is the reference evaluator. Bounds are conservative
axis-aligned boxes: a bound may be larger than the exact surface but never
excludes a reachable point. Admission rejects excessive nodes, recursion,
repetition, generated primitives and memory before evaluation. The common CPU
and shader marches share conservative field gradient bounds over each clipped
ray interval; strong displacement or deformation exceeding the film profile's
gradient limit is diagnosed before export. A public bounded march can
distinguish exhausted steps from a geometric miss. Reference-point,
CSG identity, clean-run seed and bounds tests live in
`tests/test_nw13_geometry.py`.

## 4. Shared compiler/player path

`tools/nw13_pipeline.py` reuses the NW-02 graph reader and NW-05 whole-graph
optimizer. It does not define a second graph model. The production graph
`fixtures/nw13/hotel_corridor.nwgraph` is backend-neutral and compiles through
the common profile:

| Item | Value |
|---|---|
| profile | `nw.common.d3d12.fl12_0.sm6_0.v1` |
| requirements digest | `sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a` |
| API / feature level / shader model | D3D12 / 12_0 / 6_0 |
| fallback | a separately built copy of the common film |

The pipeline tests cover canonical semantic serialization, versioning,
semantic hashing, profile selection, reachability, frequency/residency
partitioning, seed identity in the inherited graph tests, and dependency-local
cache invalidation. Static work stays in the initialization partition;
frame-dependent and History work is identified in every fixed-tick schedule.
An explicit migration handles the short-lived v0 production envelope.

Studio uses the existing authoring session, so a failed compile keeps the last
valid snapshot, diagnostics carry the affected node/port/operator identity and
only the changed node's transitive dependents are invalidated. Geometry bounds
and admission diagnostics are reported before any GPU work.

## 5. Scene, animation, cameras and transport

[`schemas/nw13-scene.v1.json`](../schemas/nw13-scene.v1.json) binds shared
geometry to stable object identities. `tools/nw13_scene.py` provides:

* rigid parent-child transform composition with hierarchy-cycle detection;
* typed position/rotation/scale tracks with linear, step and smoothstep
  interpolation;
* a hinged door and a prop that follows its animated parent;
* camera pose/target/projection, shot cuts and bounded transitions;
* camera motion independent of action time;
* diagnostics for cycles, invalid transforms, degenerate cameras, invalid
  clipping planes and exceeded bounds;
* fixed-tick transport with freeze, reverse, resume, cut notification and a
  declared one-shot cue policy that never duplicates a cue in one generation.

The film compiler derives one exact integer timeline for shader action,
camera cuts and audio cue bindings, including authored tick-zero cues. Studio
and the common standalone exporter use the same graph-aware NWAS preparation;
neither substitutes the source note's action tick for its presentation onset.

## 6. Common rendering and inline ray queries

The film graph connects a named geometry library to `nw.shader.film`.
The stateless `nw.render.film` still feeds `nw.render.present` directly;
the feedback-enabled film uses the typed frame producer and History node. The library contains the source
solids and their dependencies. The shared optimizer and offline compiler
specialize the film pass from those nodes. The checked-in graph is the
authoritative editable runtime input. Its geometry and scene companion JSON
files are import inputs, not substitutions during evidence generation.
Studio can preview the graph through
the existing Windows package host or the CPU reference renderer.

The SM 6.0 common compute pass traces bounded solids against the current
transforms. The separately linked SM 6.5 film uses inline ray queries to find
candidate solids from a swept-bounds acceleration structure. Both paths
evaluate detailed intersections and material response at the current tick.
The optional player builds one BLAS and one TLAS at startup and performs no
per-frame acceleration builds. Its runtime checks DXR 1.1 and SM 6.5 before
allocating the acceleration resources.

Surface response parameters are effective base color, roughness,
metallic/specular response, emission, local light falloff/range, reflection
roughness and miss radiance. Unsupported requests fail diagnostically before
GPU work.

The reference shading contract is:

| Input | Realization |
|---|---|
| effective base color | scene material RGB(A), multiplied by local light color |
| roughness | bounded `[0,1]`; controls specular exponent and reflection mixing |
| metallic / specular | bounded `[0,1]`; metallic selects the one-bounce reflection even for off-camera objects |
| emission | added after local lighting, so the flash/lamp remain visible in WARP/reference images |
| local light falloff/range | point lights use `(1-d/range)^2 * intensity/(1+d^2)` and are skipped beyond `range` |
| reflection roughness | metallic response is mixed with `(1-roughness*0.5)` |
| miss radiance | deterministic directional sky used when a shadow/reflection ray misses |

## 7. Particles, history and composition

[`schemas/nw13-particles.v1.json`](../schemas/nw13-particles.v1.json)
supports seeded emitters with animated origins and world-space motion. The
film pass reconstructs its bounded particle cycle from the 120 Hz action
tick. A particle samples its emitter at the spawn tick and compares its
positive linear view-space depth with the scene depth at the covered pixel.
The film composites straight-alpha particles before spatial bloom and
tonemapping.

The film's public graph connects `nw.render.film_frame@1.0.0` to
`nw.feedback.scene_image@1.0.0` with three typed views from the same frame:
opaque color, positive linear view-space depth, and camera metadata. The
previous input is owned by the shared PackagePlayer History scheduler and
cannot be authored as a graph edge. The optional ray-query AS belongs only to
the film producer; the feedback pass has its own current and previous SRVs.

This one-tap effect reprojects the preceding raw film sample and blends
within a declared depth tolerance. It does not recursively feed a blended
image back into itself. The scheduler reconstructs at most one previous
120 Hz sample plus the exact presentation frame, including after a backward
seek. At a cut or an authored reversal the feedback pass rejects the prior
epoch. Previous data outside the camera frustum or incompatible with the
current depth is also rejected. The package has no baked checkpoint or
serialized initial pixel buffer for this state type. The two scene passes
are charged to the same per-frame work limit.
Both package readers enforce the versioned command order and bindings: the
prior sample is copied before the current render, and the distinct prior
and current views are sampled by the terminal composite.

Standalone measurement includes a zero-weight control export: the authored
flash must leave a visible echo at tick 150400, while the shot cut at tick
192000 must exactly match the no-feedback capture. The same oracle is used by
Studio reference preview. Native results are distinct from reference and
compiled-shader checks.

## 8. Versioned audio

The public payload is
[`schemas/nw13-instrument-sequence.v2.json`](../schemas/nw13-instrument-sequence.v2.json).
`tools/nw13_audio.py` compiles it to NWAS v2 for the
shared procedural-audio/player path:

* selectable sine, square, saw, triangle and seeded noise waveforms;
* attack/decay/sustain/release envelopes;
* bounded stable one-pole low-pass state;
* gain and equal-power pan;
* separate music/effect tracks and bus automation;
* distinct lead, bass, percussion and event effects.

The player retains NWAS v1 decoding and a 48 kHz authoritative sample clock.
NWAS v2 uses stereo PCM in offline WAV and WASAPI playback. Sequential
refills carry voice and filter state. Seeking reconstructs the active filter
from at most two one-second windows per active voice.
Diagnostics cover event, voice, filter-state and memory overflow. Offline
samples are identical across chunk partitions, audiovisual cues align within
one offline output frame, and transport cues are not duplicated.

## 9. Original production and retained evidence

[`fixtures/nw13/hotel_corridor.production.json`](../fixtures/nw13/hotel_corridor.production.json)
binds the editable graph, geometry, scene, particle emitter and song. It is an
original hotel-room/corridor sequence with an articulated character, held prop,
hinged door, parallax, corridor cut, camera motion around frozen action,
reverse/resume transport states, a synchronized flash/transient,
depth-occluded particles, a moving shadow and a material-aware reflection.

The warm doorway lamp's emitter sits just below and inboard of its opaque
globe, rather than inside it. The same steady light reaches the corridor floor
and room surfaces without the timed flash. CPU checks isolate it from
emission, flash and reflections, show that moving it inside the globe blocks
direct light again, and verify a cast shadow from the separate moving
occluder. A mirror bounce and the short flash are checked independently. Both
editable raster profiles share these authored inputs. These checks and the
retained images are CPU evidence, not a new physical GPU capture or a change
to the native admission limits.

Regression crops use the inspection profile's true 320×180 pixel centers,
without rendering additional full inspection frames in CI. Existing 48×27
native scene probes reuse the lit frame and compare two independent graph
edits: turning the practical off and placing it back inside its globe. Their
nonflash receiver must darken by the expected amount and the dark controls
must agree, for Common and any admitted inline-ray arm. This does not add a
physical run or change artifact byte policy.

Every visible/audible contribution maps to editable nodes, scene objects and
audio tracks, with catalog provenance or an
`independently_authored` label. The retained evidence is:

* [`fixtures/nw13/evidence/frames.v1.json`](../fixtures/nw13/evidence/frames.v1.json)
  with actual fixed-tick PPM frames, region checks, declared tolerances and
  source hashes;
* [`fixtures/nw13/evidence/contact_sheet.ppm`](../fixtures/nw13/evidence/contact_sheet.ppm)
  covering edits, the shot cut and transport states.

Regenerate with:

```sh
PYTHONPATH=tools python - <<'PY'
from pathlib import Path
import nw13_production as production
root = Path('.').resolve()
document = production.load_production(root, 'fixtures/nw13/hotel_corridor.production.json')
production.render_evidence(root, document, output_dir='build/nw13-evidence')
PY
```

## 10. Optional lowerings and eligibility

The machine-readable matrix is produced by
`tools/nw13_evidence.optional_lowering_matrix()` and recorded in
[`benchmarks/nw13/optional-lowering.v1.json`](../benchmarks/nw13/optional-lowering.v1.json).
Functional execution, correctness proofs, numerical differences, performance
and adoption are reported separately in
[`benchmarks/nw13/evidence-status.v1.json`](../benchmarks/nw13/evidence-status.v1.json).
Statuses are deliberately separate:

| Technique | Status | Decision |
|---|---|---|
| DXR inline ray query | `capability_gated_optional` | production candidate; matched physical acceptance is pending |
| Mesh shader | `pending_unavailable` | defer (NW-11 per-device decisions pending) |
| Work Graphs | `experimental` | defer until one bounded experiment meets the predeclared criterion |
| SER | `pending_unavailable` | defer; requires measured divergence and end-to-end gain |
| OMM | `not_applicable` | omit; no alpha-tested content |
| Micro-Mesh | `pending_unavailable` | defer; requires stable redistributable toolchain and measured total benefit |

Training-free ReSTIR/RTXDI, DDGI, SHaRC and NRD are distinguished from
separately assessed pretrained DLSS SR/DLAA, RR and FG/MFG. Online NRC and
asset-specific fitting are excluded. No nodewerk-owned dataset preparation,
training, fine-tuning or per-production fitting enters the pipeline. Any
future inference adoption must use fixed externally trained artifacts and
reset history correctly; frame generation preserves simulation and audio
clocks.

The bounded Work Graphs experiment is recorded in
[`benchmarks/nw13/work-graph-experiment.v1.json`](../benchmarks/nw13/work-graph-experiment.v1.json).
The common film and its independently built fallback use bounded compute
tracing, not raster surface selection; the optional film arm is the NW-13
inline ray query compute lowering. The separate
[NW-11 mesh result](../benchmarks/nw11/decisions/mesh-shader.v1.json)
remains pending on both representative devices and does not promote any
NW-13 feature.

### Run the Work Graphs experiment from its immutable CI artifact

Use `nw13-work-graph-physical-<tested-sha>` from the selected **NW-13
Procedural Film** Actions run, not the ordinary film archive or an older
checkout. The tested SHA may be the PR merge-test commit. It contains the
exact built EXE, both DXIL files, the shared capability probe, sources,
an isolated Python runtime, the launcher's complete dependency inventory,
and the conventional hosted WARP receipt for those exact inputs. Hosted WARP
does not measure the optional arm or physical performance.

Keep the original downloaded ZIP. Obtain
`work-graph-physical-trust.json` independently from the same run's job
summary or separate Windows validation artifact, not from the Work Graphs
ZIP. Confirm the artifact ID, run, attempt, tested commit and archive digest
against GitHub's authenticated run and artifact metadata. Then, on the
physical Windows desktop, verify the original ZIP before extracting it or
executing anything from it:

```powershell
$zip = "C:\nw13\work-graphs.zip"
$trustFile = "C:\nw13\work-graph-physical-trust.json"
$commit = "<exact tested SHA from the GitHub run>"
$bundle = "C:\nw13\work-graphs"
$trust = Get-Content -LiteralPath $trustFile -Raw | ConvertFrom-Json
if ($trust.commit -cne $commit -or
    (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant() -cne $trust.archive_sha256) {
    throw "Wrong GitHub Work Graphs archive"
}
if (Test-Path -LiteralPath $bundle) { throw "Use a fresh extraction directory" }
Expand-Archive -LiteralPath $zip -DestinationPath $bundle
$launch = Join-Path $bundle "run-work-graphs.ps1"
& $launch -Archive $zip -TrustRecord $trustFile -ExpectedCommit $commit -VerifyOnly
if ($LASTEXITCODE -ne 0) { throw "Work Graphs verification failed" }
```

Choose the physical adapter from the verified probe. The probe's default
query lists adapter indexes; query the intended non-software index explicitly
to get its LUID (here `$index` is the index you chose):

```powershell
$probe = Join-Path $bundle "bin/nw11_capability_probe.exe"
(& $probe | ConvertFrom-Json).adapters | Format-Table
$index = [int](Read-Host "Index of the intended non-software adapter")
$luid = (& $probe --adapter-index $index | ConvertFrom-Json).adapter.adapter_luid
& $launch -Archive $zip -TrustRecord $trustFile -ExpectedCommit $commit `
    -AdapterLuid $luid -OutputDirectory "C:\nw13\work-graphs-result"
```

This uses the existing desktop session and installed GPU/Windows drivers.
It requires no checkout, Python installation, compiler, reboot, GPU tuning
or network access after downloading and verifying the GitHub inputs. Keep
the output outside the archive. The runner checks the physical host, PCI
identity and operating controls with the shared validators and re-verifies
the complete input inventory before and after dispatch.

The conventional and Work Graphs arms route 1,024 deterministic candidates
through the same visibility and shading functions on one explicitly selected
D3D12 device and queue. One warm-up per arm precedes nine alternating pairs.
Every dispatch verifies all output slots against the CPU oracle after
poisoning the prior values. The runner retains raw begin/end GPU timestamps,
queue frequency, per-arm output checks and backing allocation in the
native observation, and independently computes the decision. Adoption of
this isolated **experiment** requires a median GPU dispatch time strictly
below 95% of conventional, exact output and at most 32 MiB of actual backing
allocation. Preparation, resets and readback are outside the timed interval.
There is no distribution-size threshold or production promotion.

Keep `work-graph-matched.json` and the raw stdout/stderr files. A measured
`reject` means a valid pair of arms did not meet the declared criterion;
`unsupported`, `failed` and `inconclusive` are separate, do not qualify as
measured rejection, and do not fill missing metrics with zero. On queried
unsupported hardware the runner exercises the conventional fallback on the
same adapter and records it separately. A successful unsupported-feature
run requires that fallback to pass the CPU oracle. If the fallback fails,
the runner retains the unsupported capability observation, reports the
overall run as `failed` and exits nonzero; neither outcome is a physical
Work Graphs measurement.

## 11. Artifacts, reproducibility and physical qualification

Every optional export binds the selected lowering, queried D3D12 capabilities,
shader model, runtime dependencies and budgets to artifact provenance.
Unsupported requests fail before GPU work. The common fallback is exported and
smoke-tested independently, including after an optional build/validation
failure. When hosted CI has the native template and pinned DXC it builds the
common artifact twice, runs it through the PackagePlayer, and records the
measured sizes/imports/smoke. Unreachable NW-13 paths are asserted to contribute
zero release code, shader bytes, imports, package sections or dependencies only
after a matched same-revision export pair is measured; otherwise those fields
remain explicitly `null`.

NW-13 distribution, executable, package and shader byte counts are reported
for comparison only, not used as acceptance limits. The evidence records
actual export file lengths, counts each delivered path once, and separately
attributes the PE image, the embedded payload and the package sections. The
size of an executable is included once: the embedded bytes are a component
of that executable, not an additional file. Explicit reports written into
the export directory are included with their actual finalized byte counts.
A single-file CLI export attributes companions only when their bytes bind to
the selected package or embedded manifest; stale same-stem files do not count.
The auxiliary file ledger binds the exact package, manifest and executable
bytes before counting its listed reports.
Captures and evidence reports outside the export folder are not part of the
measured distribution.
Memory and acceleration-structure budgets, package integrity and bounds,
image checks, smoke and reproducibility requirements still apply.
The independent NW-11 common/fallback WARP smoke remains runnable after a
film rejection, without converting the Windows job result to success.

`tools/nw13_evidence.py` also emits matched-arm ledgers. Distribution bytes,
shader bytes, startup, committed memory/VRAM, CPU submission, GPU time and
image error are recorded; unavailable observations stay explicit `null` with
their names, never zero. `tools/nw13_artifact_measure.py` refuses to claim an
unexecuted smoke, and independent rebuild/provenance and validation-bundle
integrity are checked in hosted CI. The artifact runner resolves the measured
commit from the clean checkout and retains the historical implementation base
as a separate field. It compares independently linked outputs and their
manifests across isolated CMake and DXC cache roots. Once the Windows
artifact runs, it retains exact-dimension finite RGBA32F readbacks and a
contact sheet across its fixed cuts, cue and transport states. Native image
checks bind a graph CPU oracle and, when supported, matched common/DXR frames.
Controlled re-exports test moving-shadow and off-camera material response;
two frames at identical frozen action must show the camera move. None of
these hosted checks establishes physical presentation timing or GPU adoption.

Use the [CI-bound physical film handoff](nw13-physical-film.md) to measure the
exact delivered players on Windows without rebuilding.

Physical GPU/audio qualification continues to use
[ADR 0009](architecture/0009-validation-and-evidence-lifecycle.md), the
[physical-validation playbook](physical-validation-playbook.md) and the shared
functional evidence helpers. The ordinary path uses the existing desktop
session, one measured feature execution and short baseline/fallback smokes.
Repeated matched runs are reserved for explicit statistical goals. Missing
hardware is `pending`, missing telemetry is `unavailable`, and startup is
recorded only as observed.

## 12. Evidence status

| Observation | Status |
|---|---|
| catalog regeneration, schemas, graph/scene/particle/audio contracts | portable verification |
| fixed-tick images, region checks, contact sheet | generated and retained; CPU reference evidence |
| independent common/fallback export identities | hosted CI contract |
| DXR and Work Graphs native experiments | executables and runners implemented, device measurements pending |
| Mesh shader, SER, OMM and Micro-Mesh | adoption status recorded per technique and workload |
| real display/audio alignment | pending; use the NW-12 physical validation path |



## Optional color and bump for ordinary solids

In the film node's `production` JSON, the versioned `solid_surface`
option binds source controls to an existing solid material ID. Edit the
child in Studio, save it, reopen the parent and export the ordinary linked
film. For example, with a solid material named `plaster`:

```json
{
  "solid_surface": {
    "version": 1,
    "materials": {
      "plaster": {
        "color": {
          "axes": [[1, 0, 0], [0, 1, 0]],
          "phase": [0.5, 0.5],
          "low": [0.25, 0.24, 0.21],
          "high": [0.85, 0.39, 0.2]
        },
        "bump": {
          "axes": [[1.25, 0, 0], [0, 1.5, 0]],
          "phase": [0.625, 0.5],
          "height": -0.12
        }
      }
    }
  }
}
```

Include color, bump, or both. Each projection maps the local solid point
to two phases in periods; changing a row's scale changes spacing. The
periodic cell has a smooth boundary; color interpolates linear RGB
endpoints, and signed bump height perturbs only the shading normal.
The material point is reconstructed only for shading, from the accepted
binary32 world-space hit and canonical prepared inverse. CPU preview and
Common use ordered binary32 products/additions for that mapping and the
field projection, not the CPU marcher's double-precision local point.
Height is a world-distance scalar; the same world-to-local inverse maps
the field derivative back to the world tangent plane. A zero bump
height has no shading effect. Neither channel changes opacity, hit,
depth, silhouette, geometry, occlusion rays, reflection direction, cut
or audio. Nonuniform and reflected static ancestry are supported when
a canonical prepared inverse and safe binary32 phase/gradient bounds
are available.

The compiler requires less than 1/256-period phase error per active row,
relative to finite operands of the same selected hit. It includes the rounded
ray product and sum, the packed affine and projection, and circular wrapping.
The CPU reference accounts for its near-advanced origin without extending
the ray budget; native Common starts at the packed eye and can use different
reflection reach at the metallic cutoff. The check is not backend geometry
parity or screen-space antialiasing. A fine pattern that cannot be certified
on a long ray or at a large offset fails with a material/instance and path
diagnostic. Rebase or reorient the scene, reduce effective frequency, or
shorten an unneeded ray segment; no fixed world-distance/frequency cap is
imposed. A disabled bump does not activate this check.

An active bump additionally requires every executed derivative intermediate
to be finite, including the weighted local axis **before** inverse and
signed height. The compiler propagates the phase and arithmetic errors
through the tangent and normalization, requiring a numerical chord error
below 1/256 on the unit shading normal for the same valid selected hit.
This is not a limit on the authored tilt. Only the shading copy of the
geometric normal is safely conditioned; the geometric ray, hit, depth,
shadow and reflection decisions still use the original normal. An invalid
legacy geometric direction keeps the unperturbed result instead of claiming
a certified bump. For a fixed unit light direction the chord bounds
diffuse-cosine error; for a non-unit vector scale by its length and add
dot rounding. It does not claim exact gate parity at grazing, or exact
specular/final color.

Native Common isolates the ordered bump-normal math in one internal scalar
call per shaded bump hit. The input is a bitwise copy of the geometric
normal; its original computation and geometric facing gate remain free to
use the stock arithmetic. The returned normal is private to shading. The
boundary adds no render resource or wire data and does not specify which
permitted geometric contraction a particular driver uses.

Supported for stateless ordinary linked-film Common solids. It is not
a texture operator, a portable material graph interface, an animation
of the transform, or a displacement. Unsupported profiles, tracked
ancestors and optional patterned DXR/DLSS builds fail explicitly.
Existing objects without these controls and existing optional paths
do not enable new rendering behavior. See the [editable qualification
fixture](../fixtures/release-samples/solid-surface/) and [independent
archive verification](ci/editable-release-samples.md).

## Optional rounded rectangle course arrays

`solid_surface` version 3 adds `rounded_rect_array` to the existing postlight
course. It uses the same editable material binding, static local coordinates,
Common renderer, ordinary exporter and package ABI. Version 1/2 documents keep
their existing accepted inputs and generated programs. A version 3 document
must contain a reachable new course; other bound materials may retain the
legacy color, bump and quartic postlight fields.

The following is a complete postlight recipe. The course has no `stagger`
member: the explicit column and row steps determine its ordered copies.
The wash retains the legacy quartic field.

```json
{
  "ground": [0.25, 0.25, 0.25],
  "course": {
    "axes": [[-0.88, 0, 0], [0, -1.32, 0]],
    "phase": [0, 0],
    "low": [0.12, 0.12, 0.12],
    "high": [1, 1, 1],
    "pattern": "rounded_rect_array",
    "flat_half": [0.22499997913837433, 0.14300000667572021],
    "inverse_edge": [40.00001525878906, 40.00001525878906],
    "columns": 2,
    "rows": 3,
    "column_step": [0.5, 0],
    "row_step": [-0.3374999761581421, -0.33399999141693115]
  },
  "wash": {
    "axes": [[-0.21, 0, 0], [0, -0.12, 0]],
    "phase": [0, 0],
    "low": [1, 1, 1],
    "high": [1, 1, 1]
  }
}
```

Put this recipe in a material's `postlight` member and set the containing
`solid_surface.version` to 3. Every floating control is converted directly
from its authored decimal to binary32. Nonfinite values, nonzero underflow,
duplicate or unknown members, mixed course keys and unused bindings reject.
Counts must use positive JSON integer spellings: `2.0`, `2e0` and booleans
are rejected. There is no separate per-demo copy-count limit.

Each flat half-size is in [0,.5), each inverse edge is positive normal
binary32, and exact rational admission requires
`flat_half + 1/inverse_edge <= .5` on each axis. This makes the patch vanish
continuously at periodic cell boundaries. Both step vectors are in [-1,1].
For each copy index, lowering computes exact rational `index*step mod 1`,
rounds once to nearest-even binary32, flushes subnormal output and folds a
rounded 1 back to 0. CPU and Common consume those same bit constants.

After the existing local projection, evaluate the wrapped base coordinate,
then add row and column offsets in that order, with a binary32 rounding after
each addition and explicit floor/subtract wrapping. The clamped axis distance
is `clamp(max(abs(q-.5)-flat_half,0)*inverse_edge,0,1)`. A patch has weight
`clamp(1-(ax*ax+ay*ay),0,1)`. Accumulate columns left to right with saturation
after every addition, then accumulate rows top to bottom the same way. Mix
the existing course endpoints with this weight. Wash, ground and the final
`2*clamp((4*ground*course)*wash,0,1)` composition are unchanged. This field
does not supply a rounded-array derivative or normal map.

The compiler reserves `32*rows*columns + 4*rows + 8` additional work units
per selected shaded hit above existing material work. It checks the real
per-pixel sample budget and reports total work across scene passes and halo
samples. Before enumerating offsets it also calculates the exact expanded
template size using fixed-width bit literals and scoped identifiers. The
complete ordinary shader is checked before array emission, and final source
and compiled blob limits remain in force. Raising a work budget cannot bypass
the existing 8 MiB shader/blob limit.

### Numeric claim and diagnostics

Every projected coordinate still requires a conditional phase bound below
1/256; existing finite inverse, direct-light and post-effect proofs remain
required. The new shape reports its own conservative factor bound instead of
using the quartic derivative estimate. With `U=2^-24`, `Z=2^-126`,
`n=rows*columns`, inverse edges `ix,iy` and phase errors `eu,ev`, the bound is:

```
Epatch = 2*ix*(eu+16*U+4*Z) + 2*iy*(ev+16*U+4*Z) + 64*U+16*Z
Ecourse = min(1,n*Epatch + 4*(n+rows)*(U+Z))
```

The existing RGB endpoint/wash/product bound then propagates this course
error through actual contrast and ground. Both factors lie in [0,2], so the
reported factor bound can be capped at 2. Diagnostics expose exact rational
fractions and upward-rounded decimal bounds for each receiver and consumer
under `solid_surface_rounded_rect_bounds`.

The [approved R2 criterion](https://github.com/Bateriusz/nodewerk/issues/114#issuecomment-7583517003)
uses a finite reported factor bound for the new shape. Every legacy quartic
row retains the existing 1/255 factor cutoff, including in a mixed version 3
document. A bound compares material arithmetic with that consumer's exact
selected ray and canonical source. It does not certify geometric hit
agreement, whole-frame CPU/native parity, antialiasing or source-demo fidelity.
Native and actual image controls remain separate evidence.

The first product consumer is the north wall in
[`samples/nw45-stairwell`](../samples/nw45-stairwell/). Its decoded source
shape is an adaptation of GlowRectOld and ordered TransformMul copies;
original bitmap quantization/filtering, color detail and bump remain open.

## Rounded-course relief for ordinary solids

Set `solid_surface.version` to 4 and add `rounded_relief` to a used material
that has a `rounded_rect_array` postlight course. The relief uses the
course's local axes, phase and array offsets. The following fields control
the independent height shape.

```json
"rounded_relief": {
  "height": 0.45,
  "flat_half": [0, 0],
  "inverse_edge": [3, 5],
  "phase_offset": [0, 0.03125]
}
```

Height is signed. Zero copies the geometric normal through to shading.
Each relative phase component is in [−.5,.5) periods. The finite binary32
half-width and inverse edge must satisfy the same per-axis support rule as
the color course. The height sums squared rounded caps, so its slope is
continuous through the support edge and the periodic seam. It can vary
inside a flat part of the color course. A live legacy `bump` and
`rounded_relief` cannot be combined on the same material.

The primary hit and the resolved camera determine two one-pixel
differentials on the tangent plane. Each existing ray sample uses four
equally weighted gradient taps over that footprint. Relief fades as a
footprint grows from half a transition width to one transition width and
as ray incidence falls from 1/128 to 1/256. The normal only affects
diffuse and specular shading. The geometric hit, depth and shadow query
continue to use the original ray and geometric normal. This follows the
same stateless, world-static Common scope as postlight v3.

Live materials with identical rows, columns and canonical row and column
steps share one relief routine. Each slot retains its own axis and phase
rows and profile bits. The selected object supplies its own inverse.
Each group reserves `384+256*rows*columns+16*rows` work units. For a group
of `k>1` live slots, add `64+4*k` within that group's charge. This covers
the second slot lookup, selected constants, argument copies and a linear
selector. Charge the largest group plus eight per point light per shaded
sample. The compiler bounds the entire shader before expanding the arrays.
The opt-in change adds no player package sections or resources.

Two or more live v4 slots can also share a constant postlight expression
when they have the same rounded layout and packed colors. Both layers must
have bit-identical endpoints, and each color component and each successive
product must be positive and normal. The products must be exact in binary32.
Matching zero-height slots can share the postlight expression. The compiler
preserves the multiply and saturation order, and this specialization relies
on the existing finite spatial weights for admitted Common hit positions.
The original array expansion bounds, work charges and numerical checks still
govern admission. `solid_surface_code_bytes` describes the emitted material
source after specialization.

Each `solid_surface_relief_bounds` row labels `normal_chord_upper` with
`normal_chord_scope` of `same-input-resolved-pixel-bases-positive-depth`.
It compares unit shading directions for the same consumed hit, geometric
normal, ray, eye, forward vector, resolved one-pixel vectors, inverse and
canonical recipe when both eye-depth decisions are positive. Exact-copy
paths preserve the geometric normal bits separately. This bound does not
establish CPU and Common hit agreement. For a comparison starting from lens
inputs, include the error in resolving the pixel vectors. For a positive
depth witness, establish positive separation of the ordered eye-depth dot
including rounding, or enclose both copy and live outcomes if uncertain.

## Point-light shadow participation

An optional versioned member of a film node's `production` JSON controls
which scene objects participate in point-light occlusion queries:

```json
"point_shadow_casters": {
  "version": 1,
  "exclude": ["roof_shell"]
}
```

The named object remains visible to primary rays. Other objects continue
casting shadows. Names are exact, case-sensitive scene object IDs; material,
geometry, parent and BVH-node names do not select objects. Exclusions resolve
to the scene's dense object order. Reordering objects resolves the names again.
The list must be nonempty and unique, every name must exist, and `version`
must be the original JSON integer `1`. Unknown or duplicate members and
numeric spellings such as `1.0` or `1e0` are rejected.

The supported path is ordinary stateless opaque Common, `production-v1`,
`cs_6_0`, O2, shadows enabled and zero reflection bounces. Every authored
light must be an actual point light, including with bare or v1 materials.
History, particles, analytic/projected surfaces, screen layers, participating
media, DXR, reconstruction and incompatible saved or command-line options
fail admission. Omission retains the original admission and emitted bytes.

The CPU query and generated primary shader apply the same object selection
after BVH bounds and self-occlusion checks. No new resource, descriptor,
package format or runtime mask is added. Only the selected `CSMain`
translation unit changes; `FilmPrepare`, `FilmRefit` and `FilmCompose`
retain their original source. Studio edit/save/reopen, ordinary standalone
compilation of otherwise eligible bare sources, and whole-film export use
this same source contract. Existing solid-surface materials still require
linked-film export; the authored NW-45 gallery is such a linked source.

Contiguous excluded ordinals coalesce into scalar ranges. Admission charges
`B = 16 + 4R` for every potentially visited object, multiplied by all scene
passes, samples, rays and authored lights, against the existing pixel-work
limit. The report also records the charge over the existing clipped-halo
dispatch sample count. This is a conservative admission bound, not a measured
GPU duration.

Production verification derives selected cues, local times, scene resources
and scheduled slots from authenticated source at each FHD/QHD/UHD extent.
It independently compiles and compares the actual delivered Windows programs
using the existing pinned Windows/Linux normalization. Expected identical
programs may share a cache within one extent; every actual repeated slot is
still compared. Selected preparation roles and the shared compositor are
also checked. Receipts report actual compile and comparison counts. A
fingerprint or an internally resealed package is insufficient on its own.

The neutral three-box fixture and codec/editor/source controls exercise the
reusable feature. Native readback and explicit source reproduction are
separate qualification steps. The first authored consumer, the NW-45 gallery
roof, retains its pending physical playback and visual acceptance obligations
in [#114](https://github.com/Bateriusz/nodewerk/issues/114).

Version 2 additionally names the point lights that can issue an occlusion
query. The `exclude` and `lights` arrays can be empty. Every entry must be a
unique, exact ID of the appropriate scene type.

```json
"point_shadow_casters": {
  "version": 2,
  "exclude": ["street_tile"],
  "lights": ["key_lamp"]
}
```

Unselected lights still contribute with their authored shading controls.
The compiled light predicate acts before issuing a shadow ray. Both the
refitted and immutable BVHs apply the object predicate before dispatching
stock, finite-receiver or ordered fracture leaf intersections. The selected
ray keeps its finite segment and the hit object's self-ignore. The admission
report counts the peak active selected lights for shadow traversal, all
authored lights for shading and selection, and the per-leaf object predicate
for each selected shadow ray. Version 1 retains its separate eligibility and
work calculation.

## Finite receivers and camera optics

`finite_receivers` is an opt-in `production` member for static, one-sided
rectangles. Each owner is an ordinary box object whose bounds enclose the
plane. The plane passes through the local origin normal to `axis`. `front`
is the sign of that normal. The two remaining axes in X/Y/Z order map to U
and V, from `uv_min` at their negative extents to `uv_max` at their positive
extents. The visible branch intersects the plane once, tests the rectangle
and finite ray interval, and supplies the owner's material, transformed
normal and UV0. Edges are inclusive, ray ends are exclusive, and equal
distance uses the authored object order. Box sides and thickness have no
visible surface. Source admission checks binary32 local extents and actual
packed static transforms against the conservative world bounds.

```json
"finite_receivers": {
  "version": 1,
  "objects": [{"object":"street_tile","axis":"y","front":1,"uv_min":[3,0],"uv_max":[99,96]}]
}
```

Each of the 1–32 owner rows must be excluded by version 2 of
`point_shadow_casters`. The initial path supports opaque stock materials and
ordered fracture alongside the planes. The plane's UV metadata is available
to the intersection and CPU oracle. The flat stock material uses its own
color and response controls. Work includes a bounded per-stock-candidate
selector and the finite intersection branch (inverse pose, segment and
rectangle comparisons, stable depth/ID, transformed normal and affine UV).

`camera_optics` gives one fixed, unblended shot a fitted content aspect and
camera-local Euler motion. The example uses ticks at the film's 48 kHz
presentation rate. `phase` contains offset, span and exact shot duration.
For `0 < t < 1` each axis uses `sin(2πf(1−t)) × (a t)²`, in radians, before
the base camera basis. The camera's authored FOV/near/far stay in effect.
The normalized phase range is closed, frequencies are 0–160 and absolute
amplitudes are at most .125. The shot must fit the current finite 256-unit
primary reach, including whole-shot object bounds.

```json
"camera_optics": {
  "version": 1, "mode": "reverse_sine_squared", "content_aspect": [2,1],
  "phase": [0,0.9,2400], "amplitude": [0,0,0.125], "frequency": [0,0,5]
}
```

Use a reduced aspect pair, for instance `[2,1]` for 2:1, and give the base
shot the same aspect. The fitted integer rectangle is derived at each output
extent. Black opaque bars retain empty depth. `FilmPrepare` evaluates the
optic pose once per prepared tick and `CSMain` resolves aperture rays.
`FilmRefit` and the whole-film compositor retain their ordinary roles. The
CPU oracle uses the same camera-local orientation and fit for full frames and
crops. These options require stateless opaque Common, `production-v1`, `cs_6_0`
and O2. They add no source-free package bank or player pipeline.

Version 2, `mode: "layered_source"`, replaces the fixed basis with two
to eight ordered `keys`. A row is `[phase, [eye_x,eye_y,eye_z],
[euler_x,euler_y,euler_z]]`. Coordinates are in the reflected-X world
chart and angles are in turns. The optical fit and the base shot lens
are constant. The admitted source key span is exactly zero to one.
Hermite interpolation uses finite nonuniform segment widths and explicit
end tangents. The selected closed source mode admits bounded position and
Euler curves and preserves the independently proved half-open phase of
each layer. The primary reach includes the entire far-plane rectangle.

`layers` contains two rows, each with `mode`, `amplitude` and
`frequency`. Inner mode 1 uses a reverse-time oscillator and a linear
ramp. Inner mode 2 uses forward time and a sine ramp. Both use the two
source gain applications. Outer mode 33 or 34 uses the corresponding
ramp/time selection, with one gain application to the closed
gradient-vector noise. Angles are in radians after the oscillator.
The outer layer composes with the already rotated inner/base basis. The
bounded approximation to source sine/cosine keeps the resulting up and
forward directions separated, including rounding at the stored
eye-to-target difference. `FilmPrepare` resolves the camera at presentation
time. Scene action and light clocks remain independent.

### Layered zoom

Version 3 uses `mode: "layered_zoom"`, the same reduced content aspect,
two to eight `[phase, eye3, eulerTurns3, zoom]` keys and two ordered layers.
Use a single fixed base shot with vertical FOV in degrees equal after packing
to `degrees(2 atan(1 / packedAspect))`. The two allowed mode pairs are

| First rotation | Second rotation |
|---|---|
| 35, vector Perlin at t, gain a | 1, sine at 1−t, gain a × t twice |
| 32, vector Perlin at t, gain a × (1−t) | 3, sine at t, gain a twice |

Each layer has three signed amplitudes in [−.25,.25] and three frequencies
in [0,323] cycles. Each local matrix multiplies its parent on the left.
Only the two direction rows need X reflection as the eye already uses
the target chart. The base Euler shortcut selects identity only below
the binary32 threshold 10⁻⁶ on every absolute turn component.

Use exactly `phase: [0,1,D]`, where D is the child duration in 1…2²⁴.
Clamp the integer presentation tick i to [0,D]. A split reuses the full
child with its local start applied once. Endpoints select their exact
keys without shake. Only 0 < i < D activates both layers. Clamp this
interior ratio to [2⁻²⁴,1−2⁻²⁴] before any sampling. The exact i/D lies
inside, so rounding cannot change the gate and clamping cannot increase
phase error. CPU and shader absolute reserves are 2⁻²⁴ and 2⁻²², covering
the [D3D §3.1.3](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm#FloatingPointRules)
reciprocal and multiply allowance of 2⁻²³ + 2⁻²⁴ + 2⁻⁴⁷. The certificate
includes their sum times the largest slope over all segments per channel.

Zoom keys are in [1,8]. The segment certificate encloses both endpoints,
every real interior derivative root, packed tangents and ordered arithmetic
with a normal-boundary allowance for flushing. A positive enclosure inside
[.5,16] is required. Key-only checks can miss an interior reversal. For
phases 0,¼,¾,1 and zooms 1,1,1,4, the middle cubic 1+2u²(u−1) reaches
19/27. The whole far rectangle and swept object distances from the full
eye enclosure must fit the existing primary reach.

The CPU oracle uses a binary64 sine and first gain on the rounded radian
argument before storing binary32 and applying the second gain. The shader
reduces that argument by the nearest integer cycle split into 6.28125 and
the residual of 2π. The high product is exact through 323 periods. The
residual argument has magnitude below 3.143, within the [DXIL Sin
domain](https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/DXIL.rst#sin).
For k rounded periods the high difference stays below 4 in magnitude.
The residual product is below .626. Including literal rounding, product and
the two subtractions costs less than (4 + 2×.626 + 4) × 2⁻²⁴ + 4×2⁻¹²⁶,
below 2⁻²⁰. Bound the sine difference by the rounded input spread plus
2⁻²⁰ for reduction, .0008 for the intrinsic and 2⁻²⁰ for the host. Check
each actual host result against an independently reduced degree-19 odd
Taylor polynomial within 2⁻²¹ before the first gain. At 3.143 the remainder
is below 10⁻⁹. Reduction and binary64 arithmetic each contribute less than
10⁻¹⁰ at these magnitudes.

The certificate uses u = 2⁻²⁴, division reserve r = 2⁻²², normal floor
F = 2⁻¹²⁶ and phase spread P = u+r. A channel can differ by twice its
largest evaluation error plus P times its largest phase derivative.
For axis frequency f the coordinate spread is f(L+2u)+4F with L = P
or P+2u+2F after reversal. Include the same phase allowances for varying
ramps. The sine argument includes the packed tau multiplication on both
paths. Apply the sine gain twice and the Perlin gain once, allowing
32u per output for products and flushing. When comparing orientations
include both outcomes of the base Euler shortcut and the absolute layer
angle spreads. The resulting row spread describes numerical disagreement.
Conditioning is required separately for every individual pose.

* Perlin's exact quintic derivative is at most 15/8. Signed unit gradients
  give a continuous lattice with component slope at most 15/4 along each
  axis. A rounded cell decision and clamped subtraction displace one
  coordinate by at most u(f+1.5)+2F. On [0,1] the seven weight operations
  cost less than 256u. Each lerp level adds at most 2.001×256u+16u and
  amplifies prior error by at most 1+512u. Three levels cost less than
  2⁻¹². Both waves stay within ±1.001 and local angles within ±.251.
* On [0,1.571] the three coefficient deviations from the seventh-degree
  Taylor polynomial and the ninth-order remainder sum to under .0007.
  Folding through four turns, including the negative integral-turn rule,
  uses at most five periods. Near a wrap allow either truncation within
  10⁻⁵ radians. Folding, quadrant boundaries and polynomial arithmetic
  together consume less than .0003 more. Each plane rotation differs
  from an orthogonal matrix by at most .002 in Frobenius norm. Each of
  three Euler evaluations and two matrix products adds at most 2⁻¹⁴.
  Packed target reconstruction at |eye| ≤ 128 adds at most 2⁻¹⁵.
  The combined row error B = (1.002)⁹(1+2⁻¹⁴)⁵−1+2⁻¹⁵ is below .02.
  Both rows have length 1±B and cross norm at least 1−2B−B².
* Let E = 2⁻¹⁶. For lengths .8 through 2¹⁹ a three-square sum has
  relative error below 2⁻²⁰. With [reciprocal square root relative error
  ≤ 2⁻²¹](https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm)
  normalization stays within E in vector norm. E also bounds unit-scale
  cross and dot errors. Both crosses have length above .9 before rounding.
  A normalized cross differs from the exact unit normal of its inputs by
  at most E + 2E/.9 < 4E. Reconstructed axes thus have lengths 1±E and
  pairwise absolute dots ≤ 5E. The Gram matrix row error is at most 13E.
* For minimum zoom z and packed aspect a, set T = (1+r)/(az(1−u)).
  The jittered pixel fraction, doubled shift and slope products fit an
  additional factor 1+E. Round C = √(1 + ((1+E)T)²(1+a²)) upward.
  At actual coefficient norm c ≤ C, the ordered ray sum adds at most E c
  arithmetic error. Its length lies within (1±14E)c. Its forward dot is
  at least 1−2E−10E c. The final normalization and dot cost at most 3E.
  Use projection bounds p = ((1−2E)/C−10E)/(1+14E)−3E and q = 1+4E.
  Require C < 2¹⁸ and p ≥ 2F.
* Near and far divide by the same positive projection. Require packed
  near × (1−r) ≥ 2F q, near × (1+r) < far × (1−r), and
  far × (1+r) < p × reach. This keeps both distances normal, strictly
  ordered after division and inside the primary interval. For example,
  at projection F32(.8) the permitted reciprocal 1.25 sends adjacent
  planes 1.75+2⁻²³ and 1.75+2×2⁻²³ to the same binary32 distance.

Only the matched `FilmPrepare` and `CSMain` exchange the vertical tangent
1/(aspect × zoom) at byte 36 of the transient header. Both cached and
direct primary reads feed the same slope expression. The authored scene
keeps base degrees and CPU diagnostics report effective degrees. Ordered
ribbons and planar layers require fixed projection and are excluded here.
The usual stateless opaque optics exclusions also apply. The linked
receiver checks the authored version, occurrence, shader slots, prepared
resource and barriers. Refit and display composition keep their old roles.

The v3 work charge is 1152 + 16 per segment, once per prepared tick.
Above the existing 1024 fixed charge, reserve 32 units for integer gating,
clamp and key selection, 32 for three period reductions and ramp choices,
32 for zoom interpolation and reciprocal projection and 32 for the base
identity test and selections. These cover the scalar operations of the
extra paths, which introduce no new loops. The existing aperture charge
is 16 per sample. The primary reads one prepared slope in place of its
trigonometric conversion. Generated source remains byte-budgeted as emitted.

## Source point lights

`source_point_lights` selects 1–32 existing opaque materials and 1–8
existing point lights per material for a range-normalized response. For each named
material and light pair, the ordinary material response and the light RGB
are multiplied by `intensity × (1 − saturate((distance/range)²))`. The
receiver clamps each light contribution before adding it. Its ambient RGB
multiplies the existing base color. Other material/light pairs use the
ordinary Common response. The separate `point_shadow_casters` declaration
still controls ray eligibility and self-ignore.

```json
"source_point_lights": {
  "version":1, "viewport":[0.25,0.75,2400], "scene_scale":1.5,
  "ambient":[0.0625,0.125,0.15625], "receivers":{"concrete":["key","fill"]},
  "movement":{
    "key":{"rate":[0,0,-1.25],"outer":[0,0,0.5],"gain":[64,1.01,0.25,1]}
  }
}
```

`viewport` is offset, span and exact child duration at 48 kHz. It agrees
with any opt-in camera and ordered fracture viewport, with a separately
scaled scene clock for these lights. Tick duration is at most `2²⁴`,
normalized phase is in `[0,1]` and `scene_scale` is in `[1/16,2]`.
`FilmPrepare` first adds `rate × scene_time` to the authored chart position
and then adds `outer`. The optional gain row is `[frequency,bias,multiplier,
constant]`. It evaluates `constant + multiplier × (sin(2π × frequency ×
scene_time) + bias)` with the ordered source operands. Null gain keeps the
authored intensity. Frequencies are in `[0,64]`, the other gain controls
are in `[0,4]`, and the gain is nonnegative throughout its domain. A
light can be static by omitting its movement row. These point owners
accept no ordinary position track, and their complete swept influence
spheres must fit the finite light domain. The light bounds cover both the
ordinary light traversal and its prepared data.

The profile requires stateless opaque Common, `production-v1`, `cs_6_0`
and O2 or O3. It adds no source-free package bank or player pipeline. It
models the normalized range and per-light clamp with the authored Nodewerk
material. Original texture, bump-map and vertex-color passes are outside
this response. Current generated source distinguishes `CSMain` from
`FilmPrepare`. `FilmRefit` and the whole-film compositor keep their existing
roles. Production derives them from the authenticated child and actual cue
schedule. Common optics, caster, fracture and point-light proof share one
pinned replay per extent. Reuse requires matching program and DXIL identity.

## Ordered static ribbons

`ordered_ribbons` version 1 is one camera-only material pass with 1–25
line owners and two ordered static marker poses in the reflected-X chart.
The recipe gives the positive numeric `material` identity, `markers`, an
ordered `lines` array and one `texture`. Each marker is a three-row,
four-column affine map. Each line gives `owner`, increasing `enqueue`,
`markers: [0,1]`, the marker-local points `a` and `b`, and its positive
`length` and `width` in chart units. The compiler reverses source enqueue
order. A missing source material has no line row. It cannot become another
line owner's alias. No ribbon participates in the opaque field or shadow
traversal.

The flat RGB byte color and two ordered circular GlowRect rows produce a
64² opaque color image. Each glow supplies `center`, `radius`, `plateau`,
RGB byte `color`, `alpha` and `power`. The writer uses a Q15 glow lookup,
converts to UNORM8, and generates all seven mip levels with rounded 2×2
averages. The reader verifies the exact mip extents, opaque alpha and the
complete mip chain. The sampler wraps both axes. It uses bilinear texels,
trilinear levels, and up to four taps along the major axis of the local
perspective UV gradient. The effective minor footprint is at least one
texel and at least one quarter of the major footprint. Degenerate gradient
values use the coarsest level. This contract defines the Nodewerk sample
positions and quantization for the selected source recipe.

Each prepared line has 32 ground-clamped points and 64 view-facing sides.
At each station the renderer uses the difference of neighboring points,
crosses its unit tangent with the current view axis, and offsets by half
the line width. Two triangles per strip use the source fan order. Shared
diagonal, strip edge and station vertices have one fixed owner within a
line. The reflected chart keeps the original V assignment. Degenerate
triangles produce no samples. A camera-independent certified box encloses
the entire strip over the admitted camera interval. `FilmPrepare` shares
one resolved camera within the first workgroup and builds the lines once
per prepared tick. The CPU reference derives the same inputs from the
editable source and resolved camera.

`CSMain` processes covered contributions at the existing center sample
after its ordinary display conversion. The shared prepared camera defines
the finite near/far interval and projected depth. A contribution qualifies
when its projected depth is less than or equal to the unchanged opaque
depth. The initial display RGB and every `2 × source × destination` update
use saturated half-up UNORM8. The later compositor receives the finished
RGB fold and the existing alpha treatment. The shader charges bounds,
every possible triangle test and constrained texture work to the per-pixel
budget.

This profile requires a stateless `production-v1` opaque Common fit with
one center sample, one fixed base shot, `cs_6_0` and O2 or O3. NFS6 contains
an `NRB1` extension, with a 32-byte header, optional intact NQF2 section,
two 48-byte markers, 72 bytes per line, and the 21,844-byte RGBA8 mip bank.
It requires one 1,024-byte prepared span per line after the ordinary
prepared ranges. The source-free readers require exact span ownership,
unique owners, descending draw ordinals, finite conservative bounds and
the ordinary initialization and prepare/refit/primary schedule. Non-opted
NFS1–5 producers continue to use their original layouts.
