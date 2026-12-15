# Candytron Stage A: Windows adapter acquisition boundary (proposed High design)

**Design R2 only.** This revises the [native-design review findings](https://github.com/Bateriusz/nodewerk/pull/292#issuecomment-7753895651) on Draft `f3f7a4917f1d779f11d9e8d281bed9886a5646e7`. It is the successor to the [scoped inert CODE acceptance](https://github.com/Bateriusz/nodewerk/pull/292#issuecomment-7753792080) on Draft 528eba10c35be8cc68cf9821b866a66b3eac49bf. Process baseline: main ddefa59378a6fd7e5fa42d28e7fcecec14167d06. Retain the [original-only Stage A R1 plan](https://github.com/Bateriusz/nodewerk/issues/290#issuecomment-7745569423) and [bounded acquisition design](https://github.com/Bateriusz/nodewerk/pull/292#issuecomment-7753528191). There is no current native collector, execution authority, observed host capability, or assumption that the original incident had the same driver/runtime. No renderer, driver, cache, production/sample, routine CI or shared ownership change. #295 uses neither this branch's writer nor a binary from this task.

## Exact-source native boundary

- Use the [repository's pinned x64 MSVC and Windows SDK](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/benchmarks/toolchain-manifest.v1.json), SDK 10.0.26100.0 at this design baseline, under the existing [authenticated Windows setup](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/.github/actions/windows-build/action.yml). Bind effective compiler/linker, architecture, target SDK/header provenance, exact source/tree and produced helper identity to the build receipt. The [pinned Microsoft header reference](https://github.com/microsoft/win32metadata/blob/c16762d41f1bd641ff8c4389ebf16ee50747129f/generation/WinSDK/RecompiledIdlHeaders/shared/d3dkmthk.h#L2631-L2660) establishes the proposed layout, not which headers a future job used. Use native SDK declarations, Unicode APIs, normal x64 packing and SDK import libraries; no handwritten FFI, ordinals, magic offsets or substituted WDK install. Verify through compile-time size/offset/field/type assertions and the neutral controls below. Stop for unsupported/missing SDK APIs: no backdoor registry or guessed fallback.
- Create a fresh DXGI factory on each acquisition; enumerate through the documented end and fail on unexpected errors after a plausible match. Use nonsoftware descriptor values, both full LUID words without signed normalization, `CheckInterfaceSupport(IID_IDXGIDevice)` for the driver version and the shared target PCI registry. Require one eligible exact target and the final live join below. This is selection evidence, not creation of a GPU device. Never select the display ordinal, name alone, historical LUID, WARP or a default device. [DXGI enumeration](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgifactory1-enumadapters1) · [current factory](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgifactory1-iscurrent) · [version query](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgiadapter-checkinterfacesupport).
- Enumerate present [GUID_DISPLAY_DEVICE_ARRIVAL](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/guid-display-device-arrival) interfaces with SetupAPI, never monitor views. The sizing round must fail with the expected insufficient-buffer status. Use bounded bytes from the sizing round; require a stable successful data round, an in-bounds terminated UTF-16 path, and the associated DEVINST from **that same call**. Assert native x64 detail header size 8, path offset 4 and independent `SP_DEVINFO_DATA.cbSize` 32. Supply the interface data's SDK size separately. Reject zero/invalid handles, changing extents, ambiguity, and anything but `ERROR_NO_MORE_ITEMS` as the normal end. Pass the opaque detail path verbatim to the documented KMT open. On the same returned handle, match both LUID words, then query a physical-adapter count of one and BDF with the typed adapter count and address structures (4 and 12 bytes). Count/address are not evidence of a PCI segment. The optional KMT physical IDs query is not necessary; if proposed later it needs the outer index-zero record, not the inner ID record. Check NTSTATUS, Win32 BOOL and CONFIGRET separately. Close every owned KMT handle and the SetupAPI set once, including nonmatching candidates and faults; never close a reported invalid handle as owned. Reject more than one same-LUID candidate even if the apparent devnode is identical. [Detail API](https://learn.microsoft.com/en-us/windows/win32/api/setupapi/nf-setupapi-setupdigetdeviceinterfacedetailw) · [KMT query types](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/d3dkmthk/ne-d3dkmthk-_kmtqueryadapterinfotype) · [KMT close](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/d3dkmthk/nf-d3dkmthk-d3dkmtcloseadapter).
- Independently obtain the eligible local CIM display controller. Resolve its nonempty complete instance using `CM_Locate_DevNodeW` in normal, present-only mode; read back the canonical instance. Independently read the path DEVINST's canonical instance; require both full canonical readbacks and current DEVINST to match. Initial supplied CIM identifier can use ordinal case-insensitive comparison to its readback (no locale, path or substring transformation). Treat instance IDs as opaque; match vendor/device/subsystem against the OS hardware ID list on that same present node, with the documented PCI fields and the exact runtime driver version. Do not use the revision suffix or device-name text to infer location. [ConfigMgr lookup](https://learn.microsoft.com/en-us/windows/win32/api/cfgmgr32/nf-cfgmgr32-cm_locate_devnodew) · [opaque identifiers](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/device-identification-strings) · [PCI hardware IDs](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/identifiers-for-pci-devices).
- Derive both leaf BDFs from PCI bus type and exact four-byte bus/address properties (UINT32 or documented nonnegative INT32 for these keys only). Check the full device high word and function low word; reject bus >255, device >31, function >7 and unknown sentinels. Compare to KMT BDF from the matched handle. On each local ConfigMgr parent walk require bounded acyclic traversal, positive evidence of the actual root at termination (not a vanished node), the same unique supported ACPI PCI root by DEVINST and canonical readback, and exact root segment key PID 19: successful UINT32, four returned bytes, 0–65535. Explicit zero passes; absent, denied, conflicting or malformed stays unavailable. No masking a packed bus, deriving segment from PCIROOT text, parsing a localized BDF or assuming LocationInfo omission is zero. [Leaf PCI address](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/wdm/ne-wdm-device_registry_property) · [parent walk](https://learn.microsoft.com/en-us/windows/win32/api/cfgmgr32/nf-cfgmgr32-cm_get_parent) · [pinned segment key](https://github.com/microsoft/win32metadata/blob/c16762d41f1bd641ff8c4389ebf16ee50747129f/generation/WinSDK/RecompiledIdlHeaders/shared/pciprop.h#L189-L193). SDK presence is not a promise that the root property is exposed on a particular desktop. A KMT PnP registry key is not a replacement for the independent present devnode witness, and ACPI evaluation, static WMI-only matching and parsing an interface path are out of scope.

## End-of-generation held identity and final seal

The first complete join is provisional. Keep the exact successful SetupAPI set,
matched interface detail and KMT handle owned while reading independent
Windows and NVIDIA evidence. At the end, with those handles still held,
enumerate a **new** present interface set to completion. Match the full opaque
path with fresh associated DEVINST; read back the canonical leaf again, walk
anew to the same canonical ACPI root, and re-read typed bus/address and root
segment through the new leaf/root references. Compare both canonical
device-instance IDs, DEVINST references, PCI bus/device/function and explicit
segment to the first witness. Re-resolve the separate CIM instance against
that new present tree, including its current driver row. Re-open the exact
candidate path under KMT as a bounded second local handle; verify the same
complete LUID, single physical adapter and typed BDF on the newly opened handle
and recheck count/BDF on the original held handle. No success if a path was
lost, rebound or became ambiguous even though its old handle is still usable.
Keep both snapshots private. Then revalidate DXGI descriptor/LUID and driver
sample on that adapter and check factory currency. This is a bounded
two-observation bracket, **not atomic OS sampling** or proof of continuity
after the seal. `IsCurrent` alone says nothing about SetupAPI or ConfigMgr.
Prove successful retirement of both local snapshots and handles before sealing
and release; neither the early match nor a late close may mint a generation.

Microsoft describes `CheckInterfaceSupport(IID_IDXGIDevice)` as an interface
UMD version query and documents package-version agreement for D3D9/11/12
starting with WDDM 2.3. Ascertain that the live sampled driver uses that
documented model and the comparison is of package-version fields before
claiming a comparable Windows/NVIDIA package tuple. If that applicability or
the comparability of the current samples is unavailable, mark the comparison
unknown and hold release under R1. Never label it the active D3D12 driver
binary, exact runtime component version, or historical incident identity.
The minimal negative is a same-model/same-driver adapter that disappears or
rebinds to another DEVINST/root or segment **after** an otherwise good first
join and NVIDIA result, while the DXGI factory remains current and its LUID
stable. Also exercise late-recheck ambiguity, changed BDF/driver, time overrun,
and retirement failure without emitting any successful seal.
[Microsoft driver comparison guidance](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgiadapter-checkinterfacesupport).

## NVIDIA provenance and loader boundary — runtime on HOLD

The proposed narrow provider remains the independently admitted, installed
native x64 System32 NVIDIA SMI, as a raw source distinct from SetupAPI/KMT/CIM.
System32 availability is **not** established as a vendor guarantee or as a
statement about this owner host. Use the OS system-directory API and an exact
local path only; no other install locations, PATH lookup, fallbacks or
downloads. Hold a canonical file object against replacement, enforce ordinary
account access, and verify the authorized publisher on the same retained
bytes used to derive file identity and hash. Independently compare signer
and **pinned public-key identity** to an approved admission record linked to
official NVIDIA distribution/publisher evidence for that package, product and
version; a matching subject string or successful generic OS trust is not a
publisher allowlist. The admission record must be independently reviewed and
bound by the coordinator to the exact Stage A caller/build, positive known
release evidence, and applicable package family. A successor signing key
requires independently source-backed NVIDIA continuity/release evidence,
exact key identity and a separately reviewed rotation before it is accepted.
No trust-on-first-use, alternate installed signed GPU tool, or self-report
from the candidate binary. This design does not invent a publisher key,
certificate hash or approved file fingerprint.

Use normal code-signing policy and same-file signature binding, prescribed
use of embedded or exact independently bound catalog member (never a loosely
matching catalog), no UI, cache-only URL retrieval and cached chain
revocation checking excluding the trusted root. Refuse absent, expired or
indeterminate required chain/revocation evidence, signature/time policy
failure or conflicting signers instead of relaxing checks or using the
network. Parent checks these facts and the admitted file's canonical identity
and measured hash before each launch and binds the launched image and receipt.
A later observed module or file mismatch is a failure, not a substitute for
pre-start admission.

At minimum the separate provider admission record must enumerate the
pre-entry and delayed dependency resolution closure of the exact image: PE
imports/delay imports, applicable API-set/KnownDLL mappings and system trust
boundary, activation-context/redirection behavior, NVML/other dynamically
looked-up NVIDIA modules in this mode, their exact canonical paths, identities
and approved content or explicitly justified system-image ownership and
version. Static PE imports do not prove what an arbitrary child can load at
runtime. Require independently supported package/loader behavior **and
enforceable pre-start controls** for all applicable edges under a minimal
allowlisted environment; use the admitted image's absolute path and a private
empty verified working directory, no ambient PATH, reparse redirection, user
DLL directories, arbitrary child options or manifest overrides. Compare
applicable committed closure evidence and bounded loaded-image observations
as defense in depth; no after-the-fact observation licenses executing an
unadmitted DLL. Do not claim that setting a parent DLL-search flag controls an
external child's loader. If the provider's dynamically resolved closure
cannot be established or constrained using a supported ordinary-account
route, do not start it. No install, driver change, elevation, WDAC/registry
change, loader injection, debugger or policy override.

The only recipe under consideration is NVIDIA's documented full read-only
query XML mode: exactly the two fixed argument tokens `-q` and `-x`, no extra
selector, query list, shell or passthrough. Require zero process exit,
complete EOF-bounded XML, one agreed supported schema/version or grammar
profile pinned by the separate provider admission, and one unambiguous
current nonvirtual target row. Match required UUID, full domain and BDF,
packed PCI/subsystem and driver fields with exact cardinality; forbid
external or network XML resolution, DTD/entity expansion, truncated payload,
duplicate consumed keys and unknown layout. Compare them independently to
the Windows/KMT final join, with no default or trusted raw output. The older
[NW51 pattern](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/tools/nw01/nw51_host.py#L36-L78)
informs fields but not path search, NUC policy or publisher trust.
Required negatives: valid Authenticode under the wrong trusted publisher;
rotated but not independently admitted key; indeterminate/offline revocation;
foreign catalog member; replacement at the expected executable path; wrong
NVML/dependency identity or user-location substitution; nonzero exit with
otherwise valid XML; unsupported or ambiguous schema. A future safe
scoped design or neutral implementation may prove refusal without any
installed provider. **Runtime HOLD:** this revision has no approved
NVIDIA package/signer/pinned schema evidence, no trusted EXE/dependency
closure and no observed System32 availability. Until those exist and the
ordinary-account route is positively bounded, no NVIDIA or live Stage A run.
[NVIDIA SMI query](https://docs.nvidia.com/deploy/nvidia-smi/index.html) ·
[Windows signature policy](https://learn.microsoft.com/en-us/windows/win32/api/wintrust/ns-wintrust-wintrust_data) ·
[Windows DLL resolution](https://learn.microsoft.com/en-us/windows/win32/dlls/dynamic-link-library-search-order).

## Parent containment, retirement, privacy

One monotonic parent epoch, preflight and A1/A2/A3 order stay as in R1. All
potentially blocking genuine reads are delegated only to an independently
pinned, exact-source helper in one parent-owned Job tree, bound to one case
generation on a private channel. Treat CIM/SetupAPI/KMT/NVIDIA as separate
fresh observations; do not reuse earlier samples or trust a file, a stale
token or a child self-report of generation. Maintain the phase cutoffs, not
just the absolute case limit: 90 s initial preflight, each 45 s case including
protected final 5 s cleanup, and 60 s reserved finalization, ≤285 s overall.
Freeze bounded acquisition/recheck/retirement and probe/retirement allowances
before release with time for all later phases. Release consumes the fresh
generation once, **only** after the final join and affirmative retirement.
Do not start the probe or next case if a phase cannot retire. Keep the existing
separate worker check of live LUID and finally the created device's LUID.

For each created helper or admitted provider child, require assignment to the
exact owned Job **at process creation** with
`STARTUPINFOEXW` and `PROC_THREAD_ATTRIBUTE_JOB_LIST`, no breakaway or
post-start assignment/fallback, and effective process count/commit and
kill-on-close limits. Verify the job/nesting/rights are supported before any
launch and stop on ambiguity; Vista-style deferred assignment or a
create-suspended-then-assign fallback is not this design. No executable may
run before Job association. Exact `PROC_THREAD_ATTRIBUTE_HANDLE_LIST`
inheritance includes only the intended child's non-pseudo stream endpoints
and, for the reviewed helper only, the dedicated private receipt endpoint.
Use child-only inherit flags, no ambient handle inheritance; parent reader,
job, unrelated files, privileges and signing material stay noninheritable.
The process handle references the expected image created in this generation.
Close parent's copies of the child writer handles promptly. If creation faults
without a reliable result, treat it as ambiguous and unretired, retain the
first observed work/launch fault separately, and drive bounded cleanup of the
already owned Job rather than proceeding or manipulating OS services. If
the launcher cannot be relied on to resolve the call, the outer owner must
still be able to retire the preowned tree without waiting endlessly for that
call.

Bound and drain stdout and stderr independently, with separate capped readers
and a third bounded private-receipt parser, concurrent where needed to avoid
pipe deadlock: retain 512 KiB per stream, 128 KiB per phase receipt, 64 MiB
staging, 512 MiB private committed memory and at most eight owned processes
including descendants. Require positive root-process exit and verified exit
code, independent confirmation of zero active Job members, EOF on every
expected channel with bounded reader retirement, and observed closure of all
owned handles. A wait timeout, kill request, process signal, Job notification,
closed parent handle or parser prefix is **not** enough by itself. Overflow,
invalid/partial receipt, orphan/inherited writer, unknown accounting, missed
EOF, stuck reader, unconfirmed creation and failed close all block success
and release. Debits and cleanup stay in frozen phase budgets; preserve the
first cause and separately record whether retirement failed. Never kill,
assign or enumerate for cleanup outside the owned tree. Bind outcome and
cleanup records to the expected process/generation. No raw identifiers,
hashes of device identities, paths, tool output, command line, or private
receipt content are published; the public allowlist is only phase, predicate
and independent cleanup status, with historical runtime unknown.
[Microsoft process/handle attributes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute) ·
[pinned JOB_LIST declaration](https://github.com/microsoft/win32metadata/blob/c16762d41f1bd641ff8c4389ebf16ee50747129f/generation/WinSDK/RecompiledIdlHeaders/um/WinBase.h#L3992-L3993) ·
[Job accounting query](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-queryinformationjobobject).

## Minimum later neutral evidence and test ownership

After separate DESIGN approval/readiness and later execution permission,
the neutral Windows proof uses one disposable selector in
`tests/pr_focused/` under the
[existing lifecycle](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/docs/ci/design-contract.md#disposable-focused-test-lifecycle-nw-56),
provisioned through the generic exact-source Focused Tests dispatcher. It is
an explicit non-default selector, with scratch private to the exact candidate
and attempt; no copied workflow, scheduling/registry exception, or new
ordinary gate. Reuse one provisioned x64 toolchain, compile/load one neutral
fixture and use injected native interfaces only. Check native ABI and
handle/Job retirement semantics, allowed-handle-only inheritance, creation-time
Job membership before the neutral child performs its first action, independent
bounded streams/EOF, inherited-writer negative, overflow, first-fault plus
cleanup failure, ambiguous/unconfirmed retirement, and late retirement within
the absolute case. Exercise late-rebind and strict provider-policy refusal
under stubs; do not launch NVIDIA, query actual adapters, create D3D devices
or run original inputs. Independent reception binds exact source/tree,
workflow/run/attempt/selector/toolchain and neutral helper/receipt identity
to affirmative terminal evidence; an admin-capable hosted mechanism observation
does not qualify an ordinary owner account, installed provider, display
adapter or physical result. Record the token/elevation class and restrictions
of the proof without publishing user identity, and keep any separately
proposed future live capability evaluation gated.

Remove every temporary `tests/pr_focused/` proof/helper and candidate-only
configuration before final qualification; verify the post-removal exact diff,
collection and mandatory complement without exceptions or skips. Retain the
immutable prior scoped receipt as mechanism evidence only; require fresh
applicable final-head review and exact post-removal integration evidence under
the existing process. Do not reuse the temporary mechanism result as final
integration or presume any rerun is authorized. This disposable proof is
separate from the proposed disposition of the five existing Draft modules.

The five old Draft-only auto-collected modules are not on main, match no functional owner in the [exact current catalog](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/ci/test-ownership.v1.json), and are not admitted demo selectors. [Portable collection](https://github.com/Bateriusz/nodewerk/blob/ddefa59378a6fd7e5fa42d28e7fcecec14167d06/tools/ci/portable_tests.py#L10-L20) requires an owner even for deferred nodes. This remains an integration hold; the existing portable assertions are not dropped by this design.

| Draft path | Cases at the design baseline | Proposed test disposition |
| --- | ---: | --- |
| tests/test_candytron_stage_a_build_receipt.py | 7 | Opt-in Stage A private build envelope, attempt and ZIP evidence |
| tests/test_candytron_stage_a_contract.py | 8 | Opt-in Stage A original-only A1/A2/A3 result/lease contract |
| tests/test_candytron_stage_a_identity.py | 6 | Opt-in Stage A target and three-source session identity contract |
| tests/test_candytron_stage_a_originals.py | 6 | Opt-in Stage A immutable Candytron originals and pair derivation |
| tests/test_candytron_stage_a_trace.py | 11 | Opt-in Stage A custody/first-fault trace and case ordering |

For the implementation review, move these exact case-specific Draft tests to explicit inert fixtures next to the existing acquisition controls, preserving assertions, check counts and local failure behavior. Update their import roots and record an explicit before/after path and test-name mapping. Verify the ordinary collected main + candidate inventory change and independently compare the mandatory engine complement and owners: no current-main required selector removed, excluded, renamed, skipped or silently deferred, and no unowned selector added. Record results of the explicit fixture run (all 38 old test cases plus current acquisition controls) separately. This is not an exemption for a generic contract: if an assertion genuinely protects a shared reusable engine or engine-CI mechanism, keep that coverage in a properly matched existing owner by demonstrated contract overlap in separate reviewed work, rather than moving an engine gate into on-demand. No edits to the shared catalog, pytest policy, CI workflow or mandatory inventory are part of this proposal. Confirm exact discovery evidence before lifting the hold; if the dispatcher requires policy changes or the match cannot be proved, hold and return to design.

**Decision requested:** independent Astra and Sol DESIGN re-review of R2. The native provider/runtime remains on HOLD with the concrete authority and loader prerequisites above. This is not permission to implement, build, dispatch, create an executable, run any native or physical check, deliver an artifact, mark Ready, or merge.
