# `.nwp` Version 1 Container Contract

- **Status:** Established by NW-03
- **Format version:** 1.0
- **Endianness:** little-endian for every multi-byte field
- **Owner:** `nodewerkc` writes; `nodewerk-player` reads

The `.nwp` container is the compiler-to-player execution contract. It is not an
authoring document. Release packages contain only execution-required data:
capability requirements, resource descriptors, primitive initialization/frame
instructions, parameter/timeline data, raw shader payloads, raw root-signature
payloads, and an integrity checksum. Source graphs, source text, source paths,
editor layout, source maps, reflection tables, and debug data are *not* present
in release packages. Those development artifacts belong in a separate
`.dev.json` sidecar and build report.

This v1 contract is established once. Later NW-03 stages and downstream tasks
must consume the same section IDs, header layout, checked reader behavior, and
raw payload rules rather than inventing a parallel format.

## File layout

```text
offset  size  field
0       8     magic = "NWPKG1\n\0"
8       2     version_major = 1
10      2     version_minor = 0
12      4     header_size = 64
16      4     flags (bit 0: release package; other bits only as defined by extensions)
20      4     reserved = 0
24      8     section_directory_offset = 64
32      8     total_size
40      4     section_count
44      4     section_entry_size = 32
48      8     checksum_offset = total_size - 32
56      8     reserved = 0
64      ...   section directory entries (32 bytes each)
...           section payloads in directory order
last 32 32    SHA-256 of every byte before the checksum
```

Each directory entry is:

```text
4   four-character section id
4   flags (must be zero in v1)
4   semantic record count (CAP=1, RES resource count, INIT/FRAM instruction
    count, PARM parameter count, RSIG root-signature record count, SHDR
    specialization count; validated against the decoded payload)
8   payload offset
8   payload byte size
4   reserved (must be zero in v1)
```

The directory is canonical: section IDs are unique and payloads are packed in
ascending four-character ID order with no overlaps or gaps. Offsets and sizes
are checked with overflow-safe arithmetic before any payload allocation.

## Sections

| ID | Contents |
| :--- | :--- |
| `CAP ` | Exactly one capability record: profile ID/digest, optional-profile identity, D3D12 feature level, shader model, resource binding/heap tiers, queues, limits, required DXGI formats, emitted shader targets, runtime/toolchain requirements, compiler/profile fingerprints, and exact required instruction opcodes. |
| `RES ` | Bounded resource descriptors: id, semantic name, kind, DXGI format, usage, pass family, fixed binding slot/space, dimensions, byte size, flags. |
| `INIT` | Initialization primitives (`init.create_resource`, `init.create_root_signature`, `init.upload_resource`, `init.upload_history_state`, `init.create_pipeline`). |
| `FRAM` | Frame primitives (`frame.set_root_signature`, `frame.set_root_constants`, `frame.set_descriptor_table`, `frame.dispatch`, `frame.simulation_step`, `frame.barrier`, `frame.present`, and the other documented opcodes). |
| `PARM` | Parameter and timeline records: canonical values, phase, component count, frame range, step, interpolation. |
| `SHDR` | Deduplicated complete DXIL shader blob table plus specialization records. |
| `RSIG` | Deduplicated complete root-signature blob table plus fixed pass-family binding records. |
| `DEVC` | Development-only sidecar metadata. It is rejected by the release reader and never written by release compilation. |
| `HIST` | NW-09 stateful extension: History declarations with state type, initial value, reset policy, fixed 120 Hz step rate, state-layout hash, exact packed float32 initial-state bytes, and distinct current/previous ping-pong resource ids. `HIST` records use layout version 2 while the package minor remains `1`. |
| `CKPT` | NW-09 optional packaged release checkpoints with explicit byte cost. Packaged/disk checkpoints are host-resident and make no portable GPU-state replay claim. |

All seven release sections (`CAP`, `RES`, `INIT`, `FRAM`, `PARM`, `SHDR`,
`RSIG`) are required exactly once. Unknown section IDs, duplicate sections,
missing required sections, and `DEVC` in release mode are rejected.

### NW-09 stateful extension

History-free exports continue to emit exactly `.nwp` version `1.0` with the
seven baseline sections and no new bytes. A document that declares NW-09
History selects the explicit, additive stateful extension:

* header minor version becomes `1` (or `2` when the optional audio extension
  is also present, since the audio minor takes precedence);
* package `flags` bit 1 (`STATEFUL_EXTENSION_FLAG`) is set;
* `HIST` is emitted when History records exist;
* `CKPT` is emitted only when the caller explicitly requests packaged release
  checkpoints.

The extended reader accepts both `1.0` and `1.1`, rejects mismatched
flag/version/section combinations, requires distinct current and previous state
resources, and requires an exact 120 Hz step rate. Checkpoint compatibility is
deterministic over checkpoint version, tick, semantic/state-layout hash, and
capability-profile ID/digest. Packaged checkpoints report their serialized byte
cost in the export report and package inspection. They are not a portable GPU
state format.

Each History state resource is a raw `DXGI_FORMAT_R32_UINT` buffer whose
`size_bytes` is exactly `values_per_element * element_count * 4`. The `HIST`
record carries the same number of packed little-endian float32 initial-state
bytes. `init.upload_history_state` fills both ping-pong resources from that
declared initial state, and the emitted compute dispatch writes the current
resource from the previous resource. No state layout is inferred from a
four-component texture format.

`frame.simulation_step` is the stateful-only fixed-step boundary. Its operands
are `(group_x, group_y, group_z, shader_ref, history_state_id)`. A packaged
player processes every required 120 Hz simulation tick in order for each
presentation frame, advancing state by exactly 400 timeline ticks per step. A
configured work cap leaves outstanding steps pending and presents the last
completed state rather than dropping ticks. `frame.copy_buffer` operands remain
the established `(source, destination)` pair; History copies the just-written
current state into the previous state.

## Capability record

`CAP` begins with `u16 section_version = 1`, `u16 flags = 0`, `u32 field_count`,
then sorted key/value fields. Unknown, duplicate, missing, or malformed fields
fail through the `package_validation` diagnostic category before bulk
allocation.

Required fields include:

- `profile_id = nw.common.d3d12.fl12_0.sm6_0.v1`
- `requirements_digest = sha256:v1:d2c53aeaebb76024b3ec89f59814a00e84aaa5131e190a802ede0a956302e17a`
- `optional_profile_id` / `optional_requirements_digest` /
  `optional_profile_separate_artifact`
- `feature_level = 0xC000` (`D3D_FEATURE_LEVEL_12_0`)
- `shader_model = 0x0060`, `shader_model_text = 6_0`
- `resource_binding_tier = 2`, `resource_heap_tier = 2`
- `direct_queue_count = 1`
- `min_windows_build = 22631`
- `required_dxgi_formats` exactly equal to the sorted set of formats emitted by
  the package resources. The math/noise fixture emits only
  `DXGI_FORMAT_R32G32B32A32_FLOAT` and `DXGI_FORMAT_R32_UINT`; depth/color
  formats are not declared unless emitted.
- `limit_max_texture_2d_dimension`, `limit_max_buffer_bytes`,
  `limit_max_compute_threads_per_group`, `max_cbv_srv_uav_descriptors_per_frame`,
  `max_sampler_descriptors_per_frame`, `max_root_signature_dword_cost`, and
  `limit_swap_chain_buffer_count` are derived from the emitted resources,
  root signatures, shaders, and frame primitives. The profile identity retains
  the full baseline maxima, but the package capability record advertises only
  requirements this artifact actually uses.
- `emitted_shader_targets` exactly matching the shader records
- `runtime_dxc_dependency = false`, `runtime_slang_dependency = false`,
  `agility_sdk_required = false`
- `toolchain_dxc_version`, `toolchain_identity`, `compiler_fingerprint`,
  `profile_fingerprint`
- `required_init_instructions` / `required_frame_instructions` exactly matching
  the emitted primitive opcodes

Release packages require `toolchain_dxc_version` to contain the pinned DXC
identity (`1.8.2407`) and `toolchain_identity` to equal
`dxc:<toolchain_dxc_version>`. Non-release development artifacts may carry a
different measured DXC identity.

`profile_fingerprint` is SHA-256 over the canonical capability fields excluding
the fingerprint itself. Unknown main-profile IDs and digest mismatches fail
closed. Unsupported optional profiles remain separate artifacts; a declared
optional identity must be well-formed, digest-matching, and marked
`optional_profile_separate_artifact = true`.

Observed GPU model, marketing generation, coverage tier, adapter-description
substrings, and PCI vendor/device identifiers are metadata only. They never
become requirements, never control validation branches, and never influence
profile selection.

## Fixed pass-family bindings

NW-03 emits the initial `compute.math_noise` family without runtime reflection:

| Semantic binding | Register | Usage |
| :--- | :--- | :--- |
| `params` | `b0` | CBV root constants / parameter block |
| `input` | `t0` | Optional SRV input |
| `output` | `u0` | UAV output |
| `sampler` | `s0` | Optional sampler |

Root parameters are also fixed: `params` occupies root parameter 0 (root
constants) and `output` occupies root parameter 1 (descriptor table). Every
`frame.set_root_constants` / `frame.set_descriptor_table` operand must select
the same root parameter as the binding it references.

### NW-06 additive pass families and instructions

NW-06 extends the v1 instruction/opcode vocabulary without changing the
container header, section IDs, directory layout, or checksum rules. These
additions are emitted only by graphs that use the NW-06 operators:

| Family | Bindings |
| :--- | :--- |
| `compute.nw06.generate` | `params` b0, `output` u0, `vertices` u1, `indices` u2 |
| `compute.nw06.instances` | `params` b0, `output` u0, `args` u1 |
| `compute.nw06.material` | `params` b0, `output` u0 |
| `compute.nw06.camera` | `params` b0, `output` u0 |
| `compute.nw06.light` | `params` b0, `output` u0 |
| `graphics.nw06.instanced` | `params` b0, `texture` t0, `instances` t1, `materials` t2, `camera` t3, `light` t4 |
| `compute.nw06.post` | `params` b0, `input` t0, `bloom` t1, `output` u0 |

The initialization opcodes are `init.set_root_signature`,
`init.set_root_constants`, `init.set_descriptor_table`, `init.dispatch`, and
`init.create_graphics_pipeline`. The frame opcodes are
`frame.set_graphics_root_signature`, `frame.set_graphics_root_constants`,
`frame.set_graphics_descriptor_table`, `frame.set_graphics_pipeline`,
`frame.set_render_targets`, and `frame.execute_indirect`. GPU generation is
initialization-only; static generators never enter `FRAM`.

`frame.execute_indirect` consumes one 20-byte
`DRAW_INDEXED_INSTANCED` argument record generated on the GPU. Resource usage
`uav_srv` exposes the same GPU resource through UAV and SRV descriptors, while
`rtv_srv` exposes RTV and SRV descriptors. Combined descriptors are player
plumbing only and do not alter the package section format.

`frame.barrier` code `13` maps to `INDIRECT_ARGUMENT`, and code `14` maps to
`ALL_SHADER_RESOURCE`; codes `0..12` retain their existing NW-04 meanings.

The resource descriptors, root-signature records, and dependent instruction
operands must agree. Duplicate bindings, out-of-contract bindings, missing
required `b0`/`u0` bindings, unknown pass families, and undeclared formats are
rejected. Later pass families must document their own fixed convention in this
file and in `PASS_FAMILY_BINDINGS` sources before emission.

### Explicit LDR raster state

The additive `init.create_graphics_pipeline_state` instruction takes a vertex
shader, pixel shader, root signature, color resource, depth resource and uint32
state. Its attachment pair is matching single-mip, single-slice RGBA8 UNORM and
D32 textures. Bits 0–1 select replace (0) or ONE+ONE add (1). Surface root
conventions `graphics.nw06.raster_surface.v3` and `.v4` also admit smooth
blend (2), with RGB `ONE + INV_SRC_COLOR`. Bits 2 and 3 enable depth read
and write, with write requiring read. Bits 4–5 select back (0), front (1)
or no culling (2). All other states reject. Winding remains
clockwise and the depth comparison is less/equal. The older graphics-pipeline
instruction keeps its existing formats, state and buffer selection.

New-state pipelines require `frame.set_indexed_mesh` with explicit vertex and
index resource references. The checked ABI is 32-byte position/normal/UV
vertices and uint32 triangle indices. They never select buffers by global
resource name. `frame.set_viewport_scissor(x,y,width,height)` takes four uint32
values and requires a positive rectangle inside the currently bound targets.
Binding render targets clears once and starts a fresh explicit-mesh epoch.
Multiple material draws reuse those attachments; they must not bind or clear
them between passes. These are literal opcode extensions: old players reject
unsupported instructions through the capability contract before execution.

## Shader and root-signature payloads

`SHDR` stores raw complete DXIL containers, not source or intermediate
expressions. Identical complete blobs are stored once and referenced by every
specialization. `RSIG` stores complete serialized D3D12 root-signature payloads
with the same deduplication rule. The payload is a DXBC container with one
`RTS0` chunk. Its 24-byte header is
`version, num_root_parameters, parameters_offset, num_static_samplers,
static_samplers_offset, flags`; each 12-byte root parameter is
`type, shader_visibility, data_offset`; parameter data is either the three
`register, space, num_32bit_values` dwords for 32-bit constants or
`num_ranges, ranges_offset` followed by 20-byte descriptor ranges. Enum values
follow D3D12 (`descriptor table = 0`, `32-bit constants = 1`; `SRV = 0`,
`UAV = 1`, `CBV = 2`, `sampler = 3`). `ID3D12Device::CreateRootSignature`
therefore receives serialized signature bytes; the package never stores a
private binding-list format. Static samplers are not part of the baseline
family. The serialized `flags` field accepts only
`ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT` (bit 0); graphics pass families require it
when their pipeline declares a vertex input layout, and compute families emit
zero. Root-signature `dword_cost` is the total D3D12 cost of all parameters
(one DWORD per descriptor table plus the number of 32-bit constants), not just
the constant count. Cross-blob function sharing is never assumed.

The reader checks DXBC magic, container size, chunk count/offsets/sizes, SFI0
feature flags, PSV0 presence, DXIL program version (`cs_6_0`, `vs_6_0`, or
`ps_6_0`), DXIL version, and LLVM 3.7 bitcode framing. Every permitted target
is structurally validated and must match the declared shader target; unknown
targets are rejected. `frame.dispatch` additionally requires a `cs_6_0` shader
and all three group dimensions in `1..65535`. Release packages reject the
`ILDB`, `ILDN`, `STAT`, `RDEF`, `RDAT`, `SPDB`, and `SPDN` chunks explicitly,
so debug/reflection metadata cannot hide merely because its payload lacks a
scanned ASCII string. Release inspection and leakage tests verify that source
paths, source text, editor names, debug data, and reflection tables are absent
while execution-required DXIL metadata (`DXIL`, `PSV0`, `SFI0`, `HASH`) remains.

## Validation ordering

The reader validates, in order:

1. magic, major/minor version, header size, reserved fields, total size;
2. section count, entry size, directory range, checksum offset;
3. SHA-256 integrity checksum;
4. unique known section IDs, flags, per-section decoded-size limits;
5. section offset/size ranges and overlap/gap checks;
6. required sections;
7. bounded section record counts, string lengths, blob lengths, and checked
   arithmetic;
8. capability identity/digest and optional-profile identity are rejected before
   bulk payload decoding;
9. capability fields, profile identity/digest, contradictions, exact emitted
   requirements, emitted targets and instruction opcodes;
10. resource dimensions/formats/bindings;
11. parameter dimensions/timeline ranges;
12. instruction operands, opcodes, phases, and resource/shader/root-signature
    references;
13. shader DXIL structure, forbidden debug/reflection chunks in release mode,
    and serialized root-signature constraints.

Section payloads must be contiguous in directory order. Padding inserted
between sections, descending section IDs, overlap, and non-contiguous payloads
are rejected so a checksum-correct package always re-encodes to the same bytes.
The aggregate decoded-memory budget is shared across the `RSIG` and `SHDR`
blob/table references, preventing a small deduplicated blob table from being
copied into thousands of specialization records. Writers, the Python reader,
and the native reader enforce the same combined limit.

No parser failure reaches GPU submission. Unknown major versions, required
sections, instructions, operand types, and shader targets are rejected.

## Integrity and hostile input

The trailing SHA-256 detects accidental corruption. It does **not** establish
authenticity, provenance, or trust: an attacker can recompute it. Parsing is
also **not** a sandbox for hostile shaders or hostile DXIL; the package reader
enforces bounded allocations and structural invariants, but shader execution
trust must come from the platform and deployment policy.

Malformed-input tests and a bounded AddressSanitizer/UndefinedBehaviorSanitizer
parser campaign cover sections, capability records, instruction operands,
dimensions, lengths, counts, offsets, and arithmetic. The campaign
configuration, corpus generation seed, executed file count, and budget are
recorded by `tools/verify_nw03.py`.

## Excluded from v1

- Runtime source compilation, runtime DXC/Slang dependencies, and Agility SDK
  redistribution.
- Universal/uber shaders; output is specialized per reachable entry point.
- Custom package compression. Any later compression must prove measured net
  savings including decoder code.
- Runtime graph parsing, editor metadata, reflection tables, and debug data in
  release packages.
- Inference of capabilities from GPU marketing names, generations, coverage
  tiers, adapter-description substrings, or PCI identifiers.

## Archival reproduction

Reproducing an archived demo requires the source graph, pinned DXC/toolchain
identity, build report, development sidecar (source maps/reflection), and the
recorded package hash. Release blobs alone are sufficient to execute, not to
re-author.

## Optional audio extension (1.2)

Minor 2 and header flag 0x4 require exactly one `AUDI` directory record containing the canonical NWAS v1 synthesis/song payload. `HIST` and `CKPT` may coexist with audio when the stateful flag 0x2 is also set. Without audio, 1.0 and 1.1 retain their existing layout. The section encodes mono PCM16 procedural synthesis with an authoritative 48 kHz tick timeline; it declares a CPU/audio playback capability, not a GPU feature. The whole NWP checksum covers the section, and the export manifest binds its SHA-256 without duplicating song bytes. The reader rejects unsupported versions, incorrect counts, bounds and flag/section mismatches. Silent generated player builds disable the audio reader and synthesis/output linkage. Audio currently requires the full package reader, not the historical frozen specialization.

## Optional linked-film extension (1.3)

Minor 3 and header flag 0x8 select a complete stateless Common cue film with
audio flag 0x4. Its header flags are exactly 12 or 13, depending on the release
bit; `HIST`/`CKPT` and the stateful flag are excluded. The extension is required
when the complete encoded `PARM` exceeds 16 MiB or an owned retained/raster film
uses the SDF-only global Glare schedule below. A claimed extension without one
of those features is invalid. All other valid models retain their previous
1.0/1.1/1.2 encoding. Earlier readers reject this explicit minor/flag.

Only `PARM` in 1.3 has a 24 MiB ceiling. Every other section and every legacy
`PARM` retains 16 MiB, each individual blob retains 8 MiB, the package retains
64 MiB, and combined decoded payloads retain 256 MiB. The public reader's
`max_section_bytes` defaults to the largest supported section (24 MiB), but
each directory entry is bounded by the smaller of the caller's allowance and
the format's version/section ceiling. An explicit 8 or 16 MiB caller allowance
therefore remains effective. The header grants only a bounded preparse
candidate; full retained/raster ownership, ordinary Common cue scheduling,
audio duration and parameter validation must still succeed before use.

The source linker applies the selected limit to every encoded parameter
record before DXC, including record envelopes, retained geometry and cage
payloads. Both package writers/readers, inspection and the ordinary player
loader use the same policy. Compact delivery reconstructs the canonical NWP
and invokes this reader; it introduces no second extended parser or runtime
path. The historical frozen specialization remains a legacy-only reader.

### Closed stateless raster ownership

The literal families `compute.nw06.raster_init`,
`graphics.nw06.raster_surface` and `compute.nw06.raster_output` use their
corresponding `.v1` conventions. They are admitted only after the complete
ordinary instruction stream proves `RasterOwnership` in both readers.
The shared clock and output retain resource IDs 1 and 2 and the existing
`compute.math_noise` descriptors (64-byte constant buffer and RGBA32F-sized
R32_UINT output buffer). The first parameter is exactly the four-byte frame
`uint` named `time`. Raster recipes introduce no scalar parameter bank.

Each bank owns its position levels, final 32-byte vertices, uint32 indices,
80-byte instance, 20-byte indirect arguments, one or two packed image/mip
buffers, and one matching RGBA8/D32 attachment pair. The fixed initialization
slots are position0..2 at 0..2, vertices at 3, indices at 4, instance at 5,
arguments at 6, and images at 7..8. Initialization roots contain only dense
one-resource UAV tables. Every dispatch begins a fresh binding epoch and
initializes exactly the declared seed/subdivision/final mesh/instance/image
role in dependency order. The readers check vertex/index size recurrences,
bounded tessellated seed counts and complete packed mip allocation/group
sequences. Native raster initialization uses typed R32_UINT views for these
buffers except the existing raw final-vertex ABI, and orders dependent writes
with UAV barriers before completing each dispatch.

The graphics root contains exactly one DWORD at b0, image SRVs at t0 and
optionally t1, and the instance SRV at t2. The output root contains exactly one
DWORD at b0, this bank's color at t0 and the shared output at u0. Stage-specific
constant instructions and every table must be rebound in the exact local
body; a compute constant instruction cannot stand in for a graphics binding.
One target bind/clear is followed by the viewport, explicit indexed mesh, one
or two ordinary indirect draws and the output dispatch. No other operation
may clear the pair between those draws.

Resources, root records and shader records belong to one reached bank; only
the declared aliases may be shared. Re-entry uses the same bank and body.
Missing initialization, stale tables, foreign bank inputs, overlapping
ownership and orphan records are fatal. Early RES decoding may defer only
same-slot collisions for exact new descriptor shapes when CAP advertises
`init.create_graphics_pipeline_state`; the completed model must still obtain
the ownership proof. That proof, never a family-name prefix or record flag,
permits repeated bank-local slots and excludes precisely those records from
the legacy transient-binding scan.

Mixed cue films retain the existing SDF bodies and global compositor/Present
suffix. Their resource/root/shader sets are the exact union of shared records,
validated old SDF records and the reached raster banks. Linked raster films
accept exactly 1920×1080, 2560×1440 and 3840×2160. Each reached bank's output
extent must match the CFA1 atlas, master output and Present. Earlier raster
banks use that extent for their scene attachments and validate the viewport
against those attachments. An RPT6 bank uses the fixed scene and filter
attachments below and projects its authored aspect in the output shader.
The exporter projects the canvas without changing scene, camera, geometry,
material or clock inputs. Independent delivery verification re-lowers the
editable source and compares the complete frame, including the viewport.
A smaller standalone package does not become a reduced linked-film contract.
A raster-only cue film has no unused SDF prepared workspace. Legacy all-SDF
and old NW-06 rules are unchanged when no new raster record or instruction is
supplied.

`raster_parts_v5` carries the `RPT5` generated indexed draw table. The
16-byte header identifies table version 1, record count and table resource
ID. Three to six 64-byte records follow in draw order. Each record contains
its draw ordinal, argument/vertex/index resource IDs, first index and count,
first vertex and count, instance resource ID, first instance and count,
vertex/pixel shader and graphics root IDs, material resource ID, and owner
ordinal. Both carrier owners must use the same complete prototype, instance
range and ordered material resources. Their argument buffers and graphics
roots are private. The third owner binds a separate prototype, one-instance
bank, private arguments and its own material passes. Each owner has one or
two rows. All first offsets are zero.

Each prototype produces its own position chain and final mesh in INIT. A
third subdivision uses position slot 7 while slots 3 and 4 retain the
indexed mesh ABI. Instance banks use slots 9 and 10. Arguments use slots
17 through 19, with each writer reading the same table at slot 8. The
readers verify all sizes and dispatches, distinct argument and transform
roles, shared read-only bindings, ordered initialization, mesh switches,
and the complete reached graph. Linked export relocates every typed resource,
root and shader reference in the table along with the ordinary program.

#### Ordered source raster ownership (RPT6)

`raster_parts_v6` uses the existing 16-byte grouped header and 64-byte rows.
The little-endian header is magic `0x36545052` (`RPT6`), version 1, count 16,
and the owning table resource ID. Its initialization parameter is
`nw.buffer.init.<table-resource-id>` with one component per uint32 and no
timeline range or interpolation. The record is uploaded once before its
argument generators run. Rows use the RPT5 fields. Each row covers its
complete indexed mesh, with first vertex and first index both zero.

Five ordered owners use four distinct mesh pairs. Owners 0 and 1 each use an
uploaded indexed-cage pair. Owners 2 and 3 share a generated mesh, instance
bank, and material image. Owner 4 uses a separate generated mesh and bank.
Every row has a private graphics root and vertex/pixel shader roles. The
fixed order and instance slices are:

| Rows | Owner and material pass order | Argument slices | First instance / count |
| --- | --- | --- | --- |
| `4r` through `4r+3`, for ranks `r=0,1,2` | Owner 0 passes 0 and 1, then owner 1 passes 0 and 1 | `2r` for owner 0, `2r+1` for owner 1 | `r / 1` for each draw |
| 12 and 13 | Owner 2 pass 0, then owner 3 pass 0 | 6 and 7 | `0 / 72` for each draw |
| 14 and 15 | Owner 4 passes 0 and 1 | 8 | `0 / 1` for each draw |

Each argument slice has its own 20-byte buffer. The nine initializer roles
take the first row for their slice at ordinals `0, 2, 4, 6, 8, 10, 12, 13,
14`. The bank-local owners use immutable instance banks in the order
`0, 0, 1, 1, 2`, with `3, 72, 1` entries of 80 bytes respectively. Their
ordered image bindings select indices `[0,1]`, `[2,3]`, `[4]`, `[4]`, and
`[5,6]`. All seven packed images have separate storage and a complete INIT
mip chain. Declared aliases are checked within the bank. Resource and root
references relocate with the frame when linked.

The literal pass families stay `compute.nw06.raster_init`,
`graphics.nw06.raster_surface`, `compute.nw06.raster_spatial`, and
`compute.nw06.raster_output`. The complete RPT6 bank uses these exact
root conventions and bindings in register space zero:

| Role | Root convention | Bindings in parameter order |
| --- | --- | --- |
| Generated mesh, instance, argument and image INIT | `compute.nw06.raster_init.v4` | Position UAVs at `u0`, `u1`, `u2`, and `u7` for the reached levels. Final mesh uses the last position UAV followed by vertices `u3` and indices `u4`. Instance banks use `u9`–`u11`, one table each. An argument writer binds table `t8` followed by its one `u17`–`u25` slice. Image and mip writers each bind their own `u32`–`u38` storage. |
| Draw | `graphics.nw06.raster_surface.v4` | One clock DWORD at `b0`, material image `t0`, instance bank `t2`. |
| Fixed filter | `compute.nw06.raster_spatial.v1` | Source `t0`, destination `u0`. |
| Output | `compute.nw06.raster_output.v3` | One clock DWORD at `b0`, scene color `t0`, filtered color `t1`, shared output `u0`. |

The table is an R32_UINT SRV at INIT slot 8. The two uploaded cage pairs
use the typed cage payloads at slots 29 and 30 and are bound by
`frame.set_indexed_mesh`. The reader verifies exact storage sizes, complete
INIT roles and dependency order, and all 16 graphics bindings and indirect
draws. Generated positions use 12-byte entries. Final meshes use 32-byte
vertices and uint32 indices. Only the exact RPT6 ownership proof admits
these conventions together.

RPT6 scene attachments are a matching 1024×1024 single-mip RGBA8 UNORM
`rtv_srv` color and D32 depth pair. The frame binds and clears that pair
once and uses viewport/scissor `(0, 0, 1024, 1024)`. It then runs five
`32×32×1` filter dispatches: one seed, three taps and one tint. Two
256×256 RGBA8 UNORM `uav_srv` textures at spatial slots 0 and 1 alternate
writes, beginning with scene color as input and finishing in slot 0. Each
stage binds its exact source and distinct destination and issues its
destination UAV barrier before dispatch.

The output extent comes from the unique static uint32 `nw05.present.width`
and `nw05.present.height` records. The shared R32_UINT output reserves
16 bytes per pixel and the final dispatch is
`(ceil(width/8), ceil(height/8), 1)`. It samples the complete fixed scene and
filtered color through the authored-aspect rectangle, recombines them before
any late color layers, and writes opaque black outside that rectangle. The
linked CFA1 and Present equality check uses this output extent. The fixed
scene and pool extents are checked separately in both readers.

Retained RDL1, RDL2, RDL3 and RDL4 camera color and depth attachments obey the same exact master
extent rule. Their producer-image and shadow attachments retain their separate
512×512 roles; equal byte area does not substitute for matching camera width
and height. The retained ownership proof exposes its checked camera extent to
the cue validator without changing the RDL1 wire layout.

### Retained RGB and fragment ownership (RDL1 and RDL2)

Retained images and rigid fragments use a separate closed program from the
unlit raster and multipart paths above. The ordinary editable operators are
specified in [retained image operators](nw06-retained-images.md). RDL2 keeps
the NWP container, Common profile, instruction vocabulary and 32-word draw
record width. It has an explicit new table type and exact families:

| Contract | RDL1 | RDL2 |
| --- | --- | --- |
| Parameter type | `retained_draws_v1` | `retained_draws_v2` |
| Header magic | `0x314c4452` (`RDL1`) | `0x324c4452` (`RDL2`) |
| Header version | 1 | 2 |
| Initialization family | `compute.nw06.retained_init` | `compute.nw06.retained_init.v2` |
| Graphics family | `graphics.nw06.retained_surface` | `graphics.nw06.retained_surface.v2` |
| Frame compute family | `compute.nw06.retained_output` | `compute.nw06.retained_output.v2` |
| Images / receivers | 1–2 images, one receiver | 1–2 paired images and receivers |
| Producer triangle maximum | 4,096 per image | 16,384 across the bank |
| Receiver fragment maximum | 1,024 | 1,536 across the bank |

The table, each owned descriptor, each root and each shader record must agree
on the table's exact version. A mixed v1/v2 film owns separate banks; it cannot
mix families inside one bank. Existing RDL1 bytes, reserved words, root layout,
draw schedule and capacity rules remain unchanged. Root records retain the
existing serialization convention `<exact-family>.v1`; that final convention
suffix versions the root binding representation, not the retained table.

The four little-endian uint32 header words are magic, version, draw count and
the owning table resource ID. The table is exactly `16 + 128 * draw_count`
bytes, with 17–80 rows. Its initialization parameter is named
`nw.buffer.init.<table-resource-id>`, has exactly one component per uint32 and
has no timeline range or interpolation. There is one upload before its first
argument-generation dispatch. Every row references this same table.

All row words are uint32. Ranges refer to the full expanded mesh buffers;
index values are already global, so the generated indirect command uses base
vertex zero. First vertex and vertex count remain independently checked
ownership metadata.

| Word(s) | Meaning |
| --- | --- |
| 0–3 | Draw ID, phase (`0` INIT / `1` FRAME), role, order within that role |
| 4 | Producer/image ordinal; combined shadows use `0xffffffff` |
| 5–7 | Argument, vertex-buffer and index-buffer resource IDs |
| 8–11 | First index, index count, first vertex, vertex count |
| 12–14 | Pose resource ID, first instance (`0`), instance count (`1`) |
| 15–17 | Unique vertex shader ID, unique pixel shader ID, root ID |
| 18–20 | Color target ID, depth target ID, retained state |
| 21–24 | Source material ID, retained image resource ID, light ordinal, face ordinal |
| 25–26 | Shared clock ID (`1` in FRAME, `0` in INIT), owning table ID |
| 27 | RDL2 receiver ordinal; `0xffffffff` for producers and combined shadows |
| 28–31 | Zero |

RDL1 requires words 27–31 to be zero and keeps its original camera row
conventions. RDL2 camera rows use the receiver's image ordinal in word 4 and
the same receiver ordinal in word 27. An absent resource reference is zero;
an absent shadow face is `0xffffffff`. Producer material IDs and receiver
material IDs are scalar source metadata in `0..65535`, never resource IDs or
runtime shader selectors. The receiver material IDs are distinct within one
RDL2 bank. A material may own more than one producer source-pass range in
RDL2, with a consistent retained state for that material. Source-pass identity
is retained by separate ordered ranges and source replay, not an extra wire
field. Darkening producer ranges must be terminal within their image.

Relocation maps every nonzero resource reference at words
`5,6,7,12,18,19,22,25,26`, shader references at `15,16` and the root at `17`,
as well as the header's table ID. Counts, offsets, source materials, image and
receiver ordinals, light/face ordinals and reserved words are not relocated.
Only the existing clock and presented-output aliases may be shared between
linked banks. Each remaining resource, root and shader record belongs to one
reachable bank; the VS and PS records are unique per draw even when their
stored shader bytes deduplicate.

The fixed root bindings use register space zero and dense root parameters in
the order below. All FRAME roots start with one clock DWORD at `b0`; graphics
roots retain the input-assembler flag. Resource IDs are learned through the
complete owned schedule rather than inferred from these role names.

| Root role | Ordered bindings after the FRAME clock, if present |
| --- | --- |
| Arguments | table `t0`, own argument buffer `u0` |
| Producer geometry | own vertices `u0`, own indices `u1`; an RGR1 bank appends recipe `t0` |
| Producer graphics | attenuation `t0` |
| Pack | own producer color `t0`, own RGBA15 work `u0`, own packed image `u1` |
| Mip | own RGBA15 work `u0`, own packed image `u1` |
| Receiver initialization | combined vertices `u0`, combined indices `u1`, attributes `u2`; an RGR1 bank appends recipe `t0` |
| Attenuation initialization | attenuation `u0` |
| Pose | attributes `t0`, poses `u0` |
| Shadow / ambient | poses `t0` |
| Each light | poses `t0`, attenuation `t1`, its six shadow depths `t2..t7` |
| Each post draw | poses `t0`, that receiver's retained image `t1` |
| Output | camera color `t0`, selected owned image `t1`, shared presented output `u0` |

RDL2 has four producer roots per image, ten shared roots and one additional
post root when there are two receivers: 14 or 19 roots in total. Separate
shadow and ambient roots remain distinct despite their identical binding
shape. The second post root binds image 1; the output root may observe either
declared image. An observation changes no producer or receiver ownership.

Each image owns a 512×512 RGBA8/D32 producer pair and ten packed RGBA8 mip
levels with ten RGBA15 working levels (349,525 texels each). Generated
receiver vertices, indices, 32-byte attributes and 64-byte poses form one
concatenated bank. A fragment owns 24 32-byte vertices and 36 uint32 indices.
Receiver ranges must be positive, disjoint, contiguous and cover exactly that
bank. Readers check aggregate triangle/fragment capacities before deriving
the exact allocation and dispatch extents. Every draw owns a separate
20-byte indirect argument resource; argument-buffer size alone proves no
range or material ownership.

Initialization generates all arguments and attenuation, then each producer's
geometry, ordered graphics ranges, corrected pack and nine dependent mip
reductions, then the combined receiver geometry/attributes. The existing
dispatch completion barriers order dependent work. Each producer target is
bound/cleared once before its ranges. No frame writes to an image or its mip
work allocation are admitted.

The FRAME body selects its cue-local clock once and evaluates one pose pass.
Twelve shadows draw the combined receiver index interval, six faces per light,
each with one target clear and the existing depth write-to-SRV transition.
One camera target bind/clear then precedes the ambient, first-light,
second-light and image-multiply phases, each iterating receiver order. With
two receivers these are two ambient, four light and two post draws. Each post
draw transitions and binds its own image. The output dispatch performs the
existing grade/presented-output conversion; Present remains the outer leaf or
film's responsibility.

Retained state values are `0x100` opaque, `0x101` cutout, `0x102` darken,
`0x103` shadow, `0x104` ambient, `0x105` light and `0x106` post. They use back
culling and clockwise front faces. Opaque/cutout/shadow/ambient use
LESS_EQUAL with depth writes; shadows disable color writes. Darken uses
LESS_EQUAL without depth writes and ZERO/SRC_COLOR RGB blending. Light uses
EQUAL without depth writes and ONE/ONE blending. Post uses EQUAL without
depth writes and DEST_COLOR/SRC_COLOR blending, producing the existing double
multiply. Darken/light/post preserve destination alpha. The ordinary explicit
raster bitfield remains a separate state grammar.

Both readers reconstruct every typed row and its full initialization/frame
schedule. They reject shifted ranges even when totals agree, mismatched
receiver/material/image/root/arguments, reused VS/PS IDs, wrong version
families, nonzero reserved words, stale relocation, foreign body access and
incompatible re-entry. Repeated linked occurrences of the same source reuse
one bank and exactly the same local body. The compiler's source replay also
binds canonical curve, geometry, material and motion inputs to each generated
shader; structural package ownership does not establish shader source or
native pixel parity by itself.

#### Source-selected geometry recipe storage (RGR1)

Renderer `nw.render.retained_passes@8.0.0` explicitly selects immutable
procedural geometry data for the existing RDL2 scene and draw schedule. Its
source ports and artist parameters are those of renderer `@2.0.0`, paired
with the existing version-2 image, assembly and fragment operators. Existing
source versions retain their original export paths. The source selector is
independent of an internal version-2 numeric helper used by another renderer;
such a helper cannot select this representation. Renderer `@9.0.0` selects the same raw
producer and receiver roles on an RDL4 bank with exactly one map. Its map
mask is 1 or 2 and must identify an existing producer. The RDL4 draw format
and material sampling slots stay unchanged. Ordinary literal RDL4 banks allow
one or two maps and own no RGR1 records. Source version 7 is separately owned by the two-group
renderer work.

Each producer geometry dispatch and the combined receiver initialization
dispatch owns one `retained_geometry_recipe_v1` initialization parameter and
one immutable SRV buffer. Parameter ID and resource ID are equal; the name is
`nw.buffer.init.<resource-id>`. There is one component per DWORD, zero
timeline start/end/step and interpolation `none`. A bank contains either all
of its geometry recipes or none. Separate legacy and RGR1 banks may coexist
in a linked film; they cannot share recipe resources.

The owning draw table determines the descriptor, root and shader INIT family.
RDL2 requires `compute.nw06.retained_init.v2` and RDL4 requires
`compute.nw06.retained_init.v4`. Cross-family substitutions are invalid even
when both recipes have identical dimensions. The descriptor has name
`geometry_recipe`, type `buffer`, usage `srv`, format
`DXGI_FORMAT_R32_UINT`, slot 14 and register space zero. It has zero texture
extents and flags, one mip and array element, and exactly the parameter's
byte size. This closed role selects a native raw SRV with `R32_TYPELESS`,
`D3D12_BUFFER_SRV_FLAG_RAW`, zero structure stride and first element, and
`size_bytes / 4` elements. The committed buffer retains its ordinary
`UNKNOWN` resource format. Other typed SRVs retain their existing views.

The geometry root appends one count-one descriptor table at `t0,space0`
after its original UAV tables. Its root parameter is 2 for a producer and
3 for the receiver. A legacy geometry root has no such binding. Both
readers bind the recipe to the matching validated geometry dispatch and
owner, rather than identifying it by a fixed compiler-local resource ID.
Each resource is created and uploaded exactly once before that bank's INIT
body. Existing upload retirement, copy-to-SRV transition and dispatch
barriers apply. The recipe is persistent, private and read-only; it is not
a FRAME input or a general root-constant parameter.

The payload is little-endian DWORD data. Its eight-word header is:

| Word | Meaning |
| --- | --- |
| 0 | Magic `0x31524752` (`RGR1`) |
| 1 | Recipe version 1 |
| 2 | Role: 1 producer, 2 combined receiver |
| 3 | Producer ordinal 0 or 1; zero for the receiver |
| 4 | Owning final RDL2 or RDL4 draw-table resource ID |
| 5 | Exact total payload byte count |
| 6 | Section count: 13 producer or 21 receiver |
| 7 | Reserved zero |

The directory starts at byte 32 and has one pair of DWORDs per section:
absolute byte offset and row count. The first row data starts at byte 136
for a producer or 200 for a receiver. Sections are in the fixed order below,
four-byte aligned, contiguous and tightly packed. There are no gaps,
overlaps, padding, duplicate entries or trailing bytes. Empty sections still
have their exact directory entry. Section strides are in DWORDs.

| Index | Common section | Stride | Producer suffix | Stride | Receiver suffix | Stride |
| --- | --- | ---: | --- | ---: | --- | ---: |
| 0 | Scale | 3 | | | | |
| 1 | Rotation, three matrix rows | 9 | | | | |
| 2 | Translation | 3 | | | | |
| 3 | Extra | 3 | | | | |
| 4 | Primitive | 4 | | | | |
| 5 | Tessellation | 3 | | | | |
| 6 | FaceIndex | 3 | | | | |
| 7 | Corner | 4 | | | | |
| 8 | Step | 4 | | | | |
| 9 | Placement | 3 | | | | |
| 10 | | | TriangleFace | 2 | FragmentFace | 2 |
| 11 | | | TriangleCorners | 3 | NormalStart | 1 |
| 12 | | | Assembly | 15 | NormalFace | 1 |
| 13 | | | | | ReceiverFirst | 1 |
| 14 | | | | | Shape | 2 |
| 15 | | | | | MotionCenter | 3 |
| 16 | | | | | Delay | 4 |
| 17 | | | | | RotationRate | 3 |
| 18 | | | | | Branch | 46 |
| 19 | | | | | Permutation | 1 |
| 20 | | | | | Gradients | 3 |

Integer topology, references and flags remain uint32. Numeric source fields
carry exact finite binary32 words in their declared positions. The format
preserves signed zero, staged source arithmetic, matrix row order, step
order and original triangle/corner order. It never stores the final vertex
or index buffers. Canonical and other applicable packing paths preserve
recipe bytes by their declared type instead of quantizing them as floats.
The existing per-parameter, section and container size limits still apply;
an opted-in source that exceeds them fails with the responsible role and
required encoded size. No truncation or representation fallback occurs.

`Primitive` stores kind (box 0, grid 1, cylinder8 2), first compact face row,
flags and transform row. Its face span ends at the next primitive's start or
the final face count. `FaceIndex` stores first corner row, corner count
(3 or 4), and the original primitive-local face ordinal. Four ordered corner
keys are stored per face, repeating the first as the fourth for a triangle.
The original face ordinal, rather than its compact rank, determines the
cylinder's side UV. `Placement` stores primitive index and a consecutive
step span. Triangle/fragment face records point to a compact placement or
branch and an absolute compact face row within the corresponding primitive.
The three triangle corner indices select valid corners of that face.

Lowering keeps source-live producer placements and faces, with all authored
steps of each kept placement. It preserves the first bitwise SRT
representative chosen by the original encounter order, including a signed
zero first encountered in an otherwise inactive source. References are
compacted by those original IDs. Receiver branches remain in source order
even when one has an empty face span. Unused face data is omitted. Empty
Extra data uses one zero float3; when every placement has an empty step span,
the Step section contains its inactive `(3,0,0,0)` sentinel.

For a receiver, Branch, Placement, Primitive and Tessellation counts agree
exactly. Branch `b` owns `Placement[b]`, whose primitive index must equal `b`,
and the matching primitive and tessellation rows. Step spans advance one
exact cursor in source order. Each receiver owns one to four consecutive
source branches; flags explicitly bind each branch to that receiver.
Fragments are partitioned by `ReceiverFirst`, use a branch in their own
partition, and retain strictly increasing original face ordinals within each
ordered branch run. Same-shape primitive pointer swaps, cross-owner
references, repeated faces and inconsistent spans are rejected.

The 46-word Branch row has flags at word 0, displacement center/size/domain/
amplitude at words 1–12, UV SRT at 13–27, three reserved zero words at 28–30,
and post-SRT at 31–45. Flag bit 0 enables displacement, bit 1 selects
position-derived UV, bit 2 is required for post-SRT, and bit 3 selects the
receiver ordinal. Higher bits are zero. Absent displacement words are exact
positive zero. This storage version has no direct-translation alternative.

`NormalStart` has exactly `4 * fragment_count + 1` entries, beginning at
zero and ending at the exact NormalFace count. Each corner has at most four
neighbors. Both readers reconstruct and compare the complete ordered
adjacency from the branch and lattice-corner keys; a same-position corner
in a different branch is not an alias. Receiver-local fragment indices
retain the original RNG seed, warm-up, skip and z/y/x draw order. Shape,
motion and noise sections retain the closed source model and algorithm
records. Readers validate field ranges, flags, topology keys, references,
reserved values and complete layout before any native INIT.

Whole-film linking relocates the parameter/resource ID and parameter name,
then only header word 4 through the owning draw-table map. Source-local
indices, ordinals, row offsets and shader arithmetic are not relocated.
Ordinary INIT/root references use their existing typed maps. Re-entry into
the same child and extent reuses its initialized bank; separate banks have
separate recipes. A recipe-only source edit must invalidate its geometry
initialization and dependent outputs even if shader bytes are identical.
Studio may use the existing complete affected-bank INIT/rebuild route.

When recipes exist, the compiler fingerprint adds
`retained_geometry_recipes_v1`, an array ordered numerically by final
`(owner_table_id, role, ordinal, resource_id)`. Each entry has exactly
`owner_table_id`, `role`, `ordinal`, `resource_id`, `recipe_sha256`,
`shader_id`, `root_id`, `root_sha256`, and `root_bindings`. SHA values cover
the canonical relocated payload and serialized root blob; bindings are
dense ordered `[name,usage,slot,space,root_parameter]` arrays. Validated
headers, INIT and roots supply these identities. The shader code cache key
is unchanged and cannot replace source-data or owner identity.

Packages without recipes retain the old fingerprint object, including the
qualified Cube UHD promotion path. Independent production verification
re-lowers source and reconstructs the optional member for every extent;
release verification compares the complete typed model. A structurally
valid, integrity-resealed recipe substitution must still fail original
source replay, and a fingerprint-only substitution must fail independent
compiler identity. Wire validity alone does not establish source or GPU
numerical equivalence.

### Static procedural image ownership (RDL3)

Renderer `nw.render.retained_passes@3.0.0` has distinct families
`compute.nw06.retained_init.v3`, `graphics.nw06.retained_surface.v3` and
`compute.nw06.retained_output.v3`. Root serialization remains version 1
(`<exact-family>.v1`). Its parameter type is `retained_draws_v3`; old table,
shader, root, mip and admission contracts retain their meanings.

RDL3 is exactly 2,080 bytes: eight little-endian uint32 header words and
sixteen 32-word draw rows. Header words are magic `0x334c4452`, version 3,
count 16, nonzero owning table resource ID, image width, image height,
branch/work-plane count, and reserved zero. Width and height are powers of
two in 2..1024; branches is 1 or 2; `width*height*branches <= 1024²`.
Derive every mip extent and prefix offset by halving both axes until the
first axis reaches one. No redundant offset/count fields or trailing bytes
are admitted. Only header word 3 relocates.

Rows retain positions 0..26 from RDL1/RDL2. Word 27 is receiver ordinal
(UINT_MAX for shadows, zero for camera rows); word 28 is source pass (zero
for shadows, the sole source range's value for camera rows); 29..31 are zero.
Material and source-pass IDs are scalar values 0..65535. All rows use FRAME,
one static vertex/index pair, first index/vertex zero, `N=3*T` indices and
vertices (`1 <= T <= 16384`), no pose, first instance zero and one instance.
Rows 0..11 are ordered shadows, six faces per light; 12..15 are ambient,
light0, light1 and post. Image ordinal is zero only for post, UINT_MAX
otherwise; only post has an image resource reference. Each draw owns its
unique 20-byte argument buffer and distinct shader pair. Resource words
5,6,7,12,18,19,22,25,26, shader words 15/16 and root word 17 relocate exactly
as typed references; zero optional references remain zero.

The 38 private resources (plus shared clock/output) use these v3 slots:

| Family / slot | Name, access, format | Exact bytes |
| --- | --- | --- |
| INIT 0 | draw_table, srv, R32_UINT | 2080 |
| INIT 1 | attenuation, uav_srv, R32_UINT | 32³×4 |
| INIT 2 / 3 | receiver_vertices uav RGBA32_FLOAT / receiver_indices uav R32_UINT | N×32 / N×4 |
| INIT 4 | image, uav_srv, R32_UINT | 4×sum(mip texels) |
| INIT 5 / 6 | image_work_a / image_work_b, uav, R32_UINT | each 8×width×height×branches |
| INIT 7 | arguments, uav, R32_UINT | 20 each, sixteen buffers |
| SURFACE 0 / 1 | color rtv_srv RGBA8 / depth dsv D32 | each 4×output width×height |
| SURFACE 2 / 3 | shadow_color rtv RGBA8 / shadow_depth dsv_srv D32 | each 4×512²; one color, twelve depths |

Buffers have zero dimensions; array/mip counts are one, flags/space zero.
Camera extent must match output and, in a film, the master canvas. Resource
identity is learned injectively from actual rows, descriptors and execution;
canonical local IDs or matching dimensions do not authorize aliasing.

Ten roots bind arguments(table t0, owned argument u0), attenuation(u0),
static geometry(vertices u0, indices u1), image(work_a u6, work_b u7, image u8),
shadow(time b0), ambient(time b0), two lights(time b0, attenuation t1, owned
shadow faces t2..t7), post(time b0, image t1), and output(time b0, color t0,
presented u0). Graphics roots have flags 1 and time is one DWORD. The image
root owns all three distinct buffers throughout every image stage.

INIT creates resources/roots/pipelines, uploads only the table, initializes
sixteen arguments, attenuation, static geometry and the finite source15
image sequence. This sequence is one work stage plus 0..4 branch affines
per branch, one merge iff two branches (matching affine parity), optional
X and Y blur pairs in that order, 0..4 global transforms, one Store15 and
one Mip15 per remaining level. At most 29 image stages are admitted. All
image-prefix work counts are width×height; each mip count is its exact
halved extent. Existing 64×1×1 compute groups and INIT UAV ordering apply.
Arguments use one thread and begin at table word 8. No INIT graphics or
FRAME pose operation exists in this bank.

FRAME sets the local timeline, executes twelve shadow draws and transitions
their depths, then one camera target bind and four camera draws, followed by
the existing grade/output dispatch and outer Present. Readers validate the
entire owned sequence, creation before use, roots, shader roles, exact work,
barriers and resource capacities. A mixed v1/v2/v3 package requires the union
of its actual bank instructions: v3's absence of INIT graphics does not
remove that requirement from an older bank. Re-entry and independent saved
source/shader replay retain the same existing authorities.

### Procedural sampled producer ownership (RDL4)

Renderer `nw.render.retained_passes@4.0.0` retains the RDL2 paired producer,
fragment and FRAME model while admitting an INIT material image from
`nw.texture.render_once@3.0.0`. At least one of its one or two producers is
sampled. Each sampled producer owns one channels15 image and exactly one
sampled material binding; several distinct source-pass ranges may use that
material. Ordinary `render_once@2.0.0` producers may occupy the other bank.
The operator admission contract is in [retained image operators](nw06-retained-images.md).

This version has parameter type `retained_draws_v4` and exact families
`compute.nw06.retained_init.v4`, `graphics.nw06.retained_surface.v4` and
`compute.nw06.retained_output.v4`. Root serialization remains
`<exact-family>.v1`. It does not extend an older version's accepted states,
header sizes, reserved words or image grammar.

The table has sixteen little-endian uint32 header words and 17–80 rows of
32 words each: exactly `64 + 128 * draw_count` bytes, at most 10,304 bytes.

| Header word(s) | Meaning |
| --- | --- |
| 0–3 | Magic `0x344c4452`, version 4, draw count, nonzero owning table ID |
| 4–5 | Producer count (1 or 2), nonzero mapped-producer bit mask |
| 6–9 | Producer 0 image width, height, work-plane count, sampled material ID |
| 10–13 | Producer 1 equivalent fields |
| 14–15 | Zero |

The map mask has no bits outside the declared producers. Every unmapped or
absent producer has four zero image fields. A mapped image has power-of-two
width and height in 2..1024, one or two work planes, and
`width * height * planes <= 1024²`. Its arbitrary source material ID is in
0..65535. Mip extents and packed offsets derive by halving both axes until
the first axis reaches one. Only the table ID in header word 3 relocates;
dimensions, mask, counts and material identities do not.

Row words 0..27 retain RDL2 meanings. Word 28 is the source-pass ID in
0..65535 for INIT producer rows and zero for every FRAME row. Words 29..31
are zero. Within each producer, `(material, source_pass)` pairs are unique,
ranges are contiguous and cover the full owned mesh, and a material has
one consistent state. Opaque/cutout rows precede sampled rows; darken rows
are terminal. The header's sampled material occurs if and only if that
producer is mapped. Its INIT rows use state `0x107`, and word 22 holds the
owned sampled image resource ID. Other INIT rows have zero in word 22.
FRAME post rows continue to reference their retained producer image.
Typed row relocation remains exactly the RDL2 reference-field mapping.

The original eleven INIT descriptor slots retain their RDL2 roles. Three
additional slots describe each map; all are buffers in register space zero,
with zero dimensions and one array/mip level:

| INIT slot | Name, access, format | Exact bytes |
| --- | --- | --- |
| 11 | sampled_image, uav_srv, R32_UINT | `4 * sum(mip texels)` |
| 12 | sampled_work_a, uav, R32_UINT | `8 * width * height * planes` |
| 13 | sampled_work_b, uav, R32_UINT | `8 * width * height * planes` |

Each map has a compute root with ordered bindings `sampled_work_a u6`,
`sampled_work_b u7`, `sampled_image u8`, and a separate graphics root with
`sampled_image t1`. The latter has the input-assembler flag and no clock.
Unmapped producers retain their ordinary attenuation graphics root. A
sampled-only producer omits that unused ordinary root. For `I` producers,
`M` mapped producers, `D` draws and `Z` sampled-only producers, the bank
owns `21 + D + 6*I + 3*M` private resources and `9 + 5*I + 2*M - Z` roots;
clock and output are the two existing shared resources. Both readers learn
every resource identity from the owned schedule and reject aliases and
extra creations even when their dimensions agree.

INIT uploads the table, initializes every argument buffer and attenuation,
then processes each producer in order. A mapped producer first runs the
same bounded source15 work/affine/merge/paired-blur/Store15/mip grammar as
RDL3, with at most 29 image stages. Its producer geometry follows. The
target pair is bound and cleared once, and the vertex/index buffers are
bound once. Every material draw explicitly binds its ordinary or sampled
graphics root and descriptors before execution. The existing graphics SRV
binding transitions the map for shader reads; a root change never clears
the target. Corrected pack and retained-image mip reductions follow all
producer ranges, then the combined receiver initialization completes INIT.
There are no FRAME accesses to the source map or its work buffers. FRAME
retains the RDL2 pose, shadow, ambient, light, post and output sequence.

`SampledMultiply2` (`0x107`) is legal only for an RDL4 INIT producer row.
It uses the ordinary producer VS and `RetainedSampledProducerPS`, clockwise
front faces with back culling, RGBA8/D32 attachments, LESS_EQUAL depth tests
with depth writes disabled, and RGB `DEST_COLOR/SRC_COLOR` additive blending.
Alpha uses ZERO/ONE and preserves destination alpha. The sampled PS uses
authored UV0, clamp/aniso4 sampling and the explicit finite fallback policy
specified by the operator contract. This state is not admitted to RDL1,
RDL2, RDL3, ordinary raster bitfields or any FRAME role.

Python and native readers reconstruct the entire bounded source15 and draw
schedule, including creation before use, stage parity, exact dispatch work,
one target clear, a fresh root binding for every draw, and the complete
owned union across mixed-version films. RDL4 return cues reuse one INIT
bank. Independent saved-source and compiled-role replay remain required;
structural acceptance alone does not establish source or pixel fidelity.

## Whole-film CFA1 title mask storage

The CFA1 header and title rows retain independent cue intervals, fades,
positions, dimensions and word offsets. First-use masks occupy contiguous,
four-byte-aligned slices after the complete row table, with zero padding and
no trailing bytes. The individual atlas blob remains bounded by 8 MiB.

Existing fitting atlases keep their exact bytes. Only QHD/UHD atlases without
a coda whose complete unshared padded representation would exceed that bound
may share mask storage. The exporter reuses the first physical offset for a
previous mask only after comparing its complete bytes and exact width/height.
It preserves every title row and compositing operation, including overlapping
titles; no shader change or image-quality reduction follows from sharing.

Both readers admit an alias only to the exact start of an earlier physically
stored mask with the same shape. Metadata, interior, padding, forward,
different-shape and coda references are invalid. An alias in an FHD or fitting
atlas is also invalid; the C++ unshared-size calculation uses 64-bit arithmetic.
Readers prove the closed storage layout. Independent source verification
separately rejects a structurally valid reference to a different authored mask.
New shared atlases require this reader revision; historical source-bound
rebuilds retain their original encoder and reader.

The private 160×90 observer retains its exact empty 28-byte CFA1 header,
single untitled SDF cue, zero local start and no coda. It cannot contain mask
aliases or owned retained/raster banks and is not a shipping render profile.

### Retained spatial post ownership (RDLB and RSP1)

Retained source 15 selects draw-table version 11 (`retained_draws_v11`,
`RDLB`) with the inherited version-10 draw, geometry, image and aperture ABI.
Draw-table header word 30 references the required `retained_spatial_post_v1`
initialization parameter and its immutable typed R32_UINT buffer at t9. Header
word 31 is zero. Earlier table markers keep their exact reserved-word rules.
Table ownership and relocated resource IDs are checked independently of local
canonical IDs. The post buffer uses retained init slot 9 in space 0.

The little-endian `RSP1` header contains sixteen u32 words in order. These
carry magic, version 1, total bytes, self resource, owner table, physical
width/height, active width/height, source radius/amplification words, stage
limit, derived stage count, and three packed RGB24 controls with a zero high
byte. The controls are Color tint, Color MUL4 gain, and Merge MUL4 gain. For
each stage, a four-word record carries the derived radius, weight, minimal
common dyadic exponent and first axis word offset from the buffer start.
Consecutive top, left, right and bottom streams each contain one row per axis
pixel. Each row has independently clamped lower/upper tap indices and little-
endian low/high words of its exact fractional remainder. There is no padding.
Both readers recompute the rows from the bound original words and extents.
They reject even in-range differences. Relocation changes only the table's
post reference and the bank's self/owner resource words.

The source domain admits positive zero or bounded normal binary32 words.
The radius is at most 100, amplification at most 4, and the declared stage
limit is 1–16. At most eight stages are reached. Source power-of-two scalings
and independent nearest-even UV endpoints must yield normal words or exact
zero. For endpoint words `a` and `b`, the modern interpolation at pixel `i`
is exactly `E*a+(2*i+1)*(b−a)/2−1/2` for axis extent `E`. The closed precision
limit is `k≤46` for the shared stage denominator `2^k`. Radius zero still
executes an ordered stage. The first pair's normalized code is quantized
before the second pair's code is added and saturated. Color applies tint and
four-times gain before one RGB8 store. Merge uses the unrounded filtered
sample in smooth `A(1−B)+B` before gain and one RGB8 store. Color and Merge
write opaque alpha. A valid partial window clamps to the active source rect.

The Color root reads Scene at t0 and writes working plane A at u1. The Blur
root reads the previous texture at t1 and the bank at t9, and writes the
opposite plane at u1. Merge reads preserved Scene at t0 and final blur at t1,
then writes the expired opposite plane at u1. Presentation reads that merged
active region at t1 with its existing time and output bindings. The two
nonaliasing RGBA8 planes use the ordinary typed SRV/UAV transitions and exact
per-frame write dominance. Independent frame validation binds the ordered
roles, resources, destination barriers, stage count, extents and dispatches.
The selected four-stage 1024×512 bank is 196,736 bytes including its header
and stage records. The cap for any admitted bank is 393,408 bytes. Compatible
earlier programs preserve underlying source and wire bytes.

## Whole-film GLA1 global display post

The optional `film_glare_v1` initialization parameter is exactly resource/ID 9,
named `nw.buffer.init.9`, with 15 components and 60 bytes. The immutable input
is a `DXGI_FORMAT_R32_UINT` SRV at slot 0. Its first ten little-endian uint32
words are magic `GLA1`, version 1, nonzero source owner, pass 31, flags 0,
global begin/end ticks, gray threshold byte (0..254), packed RGB tint with a
zero high byte, and reserved zero. Five binary32 words follow: two positive
normalized radii in 2^-16..0.125, two gains in 0..4 and smoothness in 0..1.
The half-open interval is nonempty, ends no later than `0xfffffffe` and
intersects the primary score. Nonfinite/subnormal controls and surplus bytes
are invalid. Ordinary all-SDF cue films retain their 1.2 encoding. A mixed
retained/raster film requires extension 1.3 and rejects every raster cue whose
half-open interval overlaps Glare. At least one SDF cue must overlap; retained
ownership is proved before admitting the ordinary Common remainder. Historical
reference kernels and private observers cannot use this effect.

INIT creates/uploads this one immutable input once. All intersecting primary
cue blocks reuse eight distinct shader records named `FilmGlareGrab`,
`FilmGlareDownsample`, `FilmGlareThreshold`, `FilmGlareX0`, `FilmGlareY0`,
`FilmGlareX1`, `FilmGlareY1`, `FilmGlareComposite` in that order. The same normal
Common root binds global time, output u0, recipe t0 and prepared workspace u1.
The suffix orders both output and prepared UAVs before the grab and the
prepared UAV between each dependent dispatch. The first/last stage uses the
full 8×8 output grid; all other stages use 64×32 groups. The existing title
atlas binding, output barrier, compositor and Present follow immediately.
Nonintersecting cues and coda keep their original eight-command title suffix.
Every raster body retains its original span ending eight commands before the
next cue, including its local/projection clock and source duration. The Glare
chain contains exactly 23 commands: eight bindings/clock/barrier commands,
eight stage dispatches and seven intervening prepared barriers. Its following
title suffix has four commands. Both readers strip and validate that global
suffix before checking the ordinary SDF body and its ordered-scene post rules.

Prepared storage is the exact maximum of the existing child requirement and
`4*width*height+1,048,576`: packed display bytes followed by two disjoint
512×256 RGBA8 ranges. Both readers derive this allocation, require the closed
root/resource/parameter/shader/upload union and validate every barrier,
binding, stage, extent and global-clock transition. Missing/extra roles,
aliased stages, a one-byte-short workspace or a changed timing block are
invalid even when the file checksum is valid. The ordinary source verifier
separately compares authored controls and each actual shader to independent
lowering; structural admission alone does not establish a rendered image.
