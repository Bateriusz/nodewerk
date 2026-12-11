# NW-54 Windows experiment draft protocol

This is development documentation, not adopted CI policy. The current
workflows do not call this module. It refuses to run in GitHub Actions,
does not query GitHub, and cannot emit a qualification receipt. Ordinary
stock integration, Windows serial pytest, shipping and physical gates are
unchanged. See [approved BUILD scope](https://github.com/Bateriusz/nodewerk/issues/216#issuecomment-7635222531).

On a **clean local** synthetic merge with the correct first-parent target
history and with the same planner environment as `tools/ci/product_plan.py`,
set `PLAN` to that planner's exact output, then run:

```sh
python -m tools.ci.windows_experiment describe --variants variants.json
```

A local `variants.json` is a JSON array of closed objects, for example:

```json
[
  {"id":"p2-1x2","kind":"production-target","shards":2,"outer":1,"ninja":2},
  {"id":"p3-2x2","kind":"production-target","shards":3,"outer":2,"ninja":2}
]
```

This describes a stock control and candidate partitions. It is not runner
admission, and equal-sized partitioning is not a runtime forecast. A requested
worker-factor treatment with too few independent units in any shard is
rejected, not silently downsized. The stock job remainder remains indivisible;
release-template and 1440p readback are described, not yet separated.
Bunt, Theta and the joint-material sample keep their original job in this
increment. No repeated work is inserted merely to fill a worker slot.

`verify-fixtures` accepts the same `--variants` plus separate `--attempt`,
`--receipts` and `--observations` JSON fixture files. It reconstructs the
expected checkout, product plan and exact per-variant lane/obligation inventory,
then requires authenticatable scopes, unique job and upload IDs, matching
archive and payload digests and successful outcomes. These are **fixtures**,
not remote observations: there is no API acquisition, download, byte hashing
or eligibility attestation. No fixture result can substitute for any stock
gate, caller verdict, performance result or real GitHub attempt.

Future work: verify the executable stock obligation predicates and exact
producer/consumer transfer, implement actual current-attempt API and byte
verification, and review a closed activation/budget against the rebased
main-targeted PR before any hosted measurement. No profile or topology has
been adopted.

## Local release-template/readback seam

The dormant release-template adapter derives the expected variant/run/attempt
scope, matches the **exact** producer name, successful upload and subsequent
attestation against supplied Actions REST-shaped fixtures, checks immutable
artifact identity and bytes, and opens only the four stock release payload
files plus its strict scope manifest. A separate consumer configures its own
release tree; the existing release helper checks effective configuration and
tool binaries against the staged signature, then imports the player and two
generated headers, never producer-local CMake state. The adapter requires the
consumer's configured DXC binary and prepares the original profiled readback
command with a new scratch root outside the checkout. The checked command
binds the actual clean Git top-level, revision, tree and child scripts as its
working directory. ZIP hashing and extraction use the same bounded private
snapshot and reject input-path replacement before import. The adapter does
not execute the prepared command.

The fixture exercises the real stock release stage/install code, not PE
execution, MSVC/DXC, or a real 1440p WARP witness. The namespaced REST fields are
an input compatibility test, not a trusted API client. Composite residual
stock obligations are not yet proof of per-command coverage and no new
producer/consumer is registered. Native target shipping, the original
readback check, and the full stock verdict have not been moved.

## Pinned production-route review fixture

`windows_production_review.py` is a local **non-authority** checker for the
stock Windows production slice. It compares the actual entire stock workflow
and Windows build action to reviewed independent #214 byte fingerprints
(normalizing CRLF/LF only), then indexes commands and their conditions in that
known YAML shape. It does not guess equivalence across unknown YAML or ignore
new predicates/dependencies. A future guarded workflow insertion fails closed
until reviewed normalization and dependency projection exist.

In an eligible ordinary production/readback plan it records the original setup,
pinned release and DXC path, separate 1440p command and upload, remaining
canonical/Cube/inspection/optional diagnostic work, and independent native
payload verification. The original single native dispatcher is recorded as
replaced, not counted as another execution alongside target units and their
aggregate. Each selected leaf has one fixture owner and exact command/target
hash; a broad succeeded job cannot substitute for a missing selected command.
Historical PR-specific, manual delivery, and NW-23 comparison modes are not
admitted by this checker and their original routes are unchanged.

Local tests feed real planner output and actual pinned workflow bytes into
the checker. The target artifact fixture runs the **stock** index assembler
and aggregate verifier with synthetic player files; only its per-target PE
verification is mocked. No compiler, DXC, hardware readback or hosted job was
run. YAML ordinals identify pinned source steps, not GitHub runtime producer
IDs or immutable uploads. Release-sample scheduling and all workflow triggers
and gates remain untouched.

## Local Windows resource review

`windows_resource_review.py` is a pure calculator for **supplied fixture
observations**, not a Windows collector, runner admission service, or stock
receipt producer. Its output always says `enabled: false` and
`source: unverified-local-fixture`. It does not guess a worker count or change
an unsupported request to a smaller configuration. It applies only to
native CPU-build study cases; serial WARP/reader/physical checks are outside
the compute pool. The existing stock worker, Ninja and toolchain policies
remain authoritative for their current users.

An eventual pinned CPython 3.12 collector needs to establish all of the
following before a separate review and bounded real Windows child smoke:

- Separate host logical count from the actual process masks. Use processor
  group APIs and `GetProcessAffinityMask` only when the current process
  and active system resolve to one group. Windows Server 2022 and later
  can span groups by default; a primary group mask is not multi-group
  proof. See [processor groups](https://learn.microsoft.com/windows/win32/procthread/processor-groups)
  and [process affinity](https://learn.microsoft.com/windows/win32/api/winbase/nf-winbase-getprocessaffinitymask).
- Query `GetProcessDefaultCpuSets`, `GetProcessDefaultCpuSetMasks` and
  `GetSystemCpuSetInformation` against the same process and handle. Observe
  the Win32 return status, required count/length, and platform ABI; a
  successful empty default is not a failed query. Compare default IDs and
  group masks when both are present, and use the correct target-process
  allocation flag to exclude CPU sets reserved elsewhere. A parked CPU is not
  itself a reservation. See [CPU Sets](https://learn.microsoft.com/windows/win32/procthread/cpu-sets)
  and [system CPU set information](https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-getsystemcpusetinformation).
- Use `IsProcessInJob` to distinguish observed non-membership from a failed
  query. In a job, `QueryInformationJobObject(NULL,` CPU-rate class `)`
  exposes only the immediate associated job. A relative hard cap or min/max
  ceiling gives an optimistic system-size upper bound, sufficient to reject
  a wider request, never proof of the available allocation; a parent may
  narrow it. Weights/soft rates are not hard capacity. Do not query
  privileged handles, alter affinity, or change containment to infer capacity.
  A preregistered unresolved-ancestor fixture profile can screen at most
  two requested aggregate slots, and unreadable immediate membership/rate
  remains ineligible. Four-slot cells are not admitted with unknown ancestors.
  See [Job Object query](https://learn.microsoft.com/windows/win32/api/jobapi2/nf-jobapi2-queryinformationjobobject)
  and [CPU-rate control](https://learn.microsoft.com/windows/win32/api/winnt/ns-winnt-jobobject_cpu_rate_control_information).
- Retain enough physical/commit reserve and independently justified memory
  envelope for the requested per-shard work. `GlobalMemoryStatusEx`
  available physical and reported process/system commit are distinct; do
  not relabel either as whole-job commit headroom. Keep applicable known
  Job memory bounds, and separately establish inherited child-process caps,
  actual compiler/Ninja/DXC concurrency, memory pressure and cleanup before
  enabling jobs. See [MEMORYSTATUSEX](https://learn.microsoft.com/windows/win32/api/sysinfoapi/ns-sysinfoapi-memorystatusex).

The fixture checker compares two adjacent observations for the same process,
rejects changed CPU evidence, takes conservative memory observations, and
keeps the existing 1×4 stock RAM floor plus the stated configuration's reserve.
These are screening controls, not runner slots, throughput, a guaranteed
memory envelope, or hosted proof. No host API, WARP, PE, release-sample,
Ready, or performance test was run for this slice.

## Offline fixed-site producer-binding fixture

`windows_producer_binding_fixture.py` exercises one **hypothetical** template,
two native-target calls and a readback call on the recognized stock plan. It
requires the clean actual local planner checkout, recomputes expected source
and target scope, and accepts no serialized producer spec. The nonexistent
reusable worker path in the local fixture is an explicit design identifier,
not an installed workflow.

The verifier keeps three inputs separate: provisioned static call-site
outputs, API-response fixtures, and ZIP bytes from the known artifact IDs.
Each static output must identify the exact caller and inner reusable workflow
repo/path/SHA, check-run ID from that same job, and its own immutable upload
step and ID/archive/manifest hashes. It matches the complete paginated
current-attempt job inventory by exact repo check-run URL and uses the API
Actions job ID separately. Before reading the closed ZIP it independently
requires eventual job success and matching artifact metadata/bytes. Whole
same-run tuples cannot move across sites without being rejected; names and
ordinals of runtime jobs are not identity.

For the local CLI, set the same authenticated planner environment and
`PLAN` as above; provide `--run`, `--outputs`, `--pages`, `--artifacts`
JSON fixtures and an absolute `--archive-directory` containing only the
selected numerical ID ZIPs. It has no network path or Actions entry.
The output fixtures are assumed to come from their designated provisioned
slots; they do **not** establish that real GitHub emitted them. A future
run must demonstrate the real same-job output link and provider SHA
semantics. GitHub artifact metadata alone does not identify its producer
job. Neither relabeled fixtures nor the readback fixture's scoped
`fixture-result.json` can authenticate raw ray bytes, replay the native
oracle, establish physical execution, or substitute for the stock verdict.
