# Childless Windows job-owner control (N3-A)

This is the first native primitive for the diagnostic supervisor. It creates a private, unnamed job and checks the **same held object**: non-inheritable handle, kill-on-close configured, neither breakaway mode, observer outside the job, and zero lifetime/active/listed processes. The factory returns a move-only owner on success. Its status distinguishes native API failures from successful observations that disagree with the policy. A failure during cleanup is recorded separately from the original failure. Call `close()` explicitly when its result matters; destruction is a fallback, not an observed successful close.

The test executable creates only empty jobs and an event. It does not create, suspend, assign, resume or kill a process. It cannot prove a watchdog, kill-on-last-close with members, nesting support, an actual scout/stock launch, WARP capability, or physical GPU behavior. No shipping target or hosted workflow invokes it.

## Build and evidence

Use an already activated x64 MSVC/SDK toolchain matching **this checkout's** `benchmarks/toolchain-manifest.v1.json`. First verify the repository's toolchain doctor, including linker/SDK provenance. From the repository root, build in a new empty directory:

```powershell
cmake -S tools/nw11/hosted_supervisor/native -B build/nw160-job-a -G Ninja -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { throw 'job-owner configure failed' }
cmake --build build/nw160-job-a --target nw160_check_empty_job
if ($LASTEXITCODE -ne 0) { throw 'job-owner build failed' }
```

For diagnostic staging repeat in an independently clean directory and compare the actual PE bytes, not just filenames. Retain the source/tree, both SHA-256 values and toolchain identity. Only a separate, authorized **childless Windows test execution** of that bound PE may claim the emitted `NW160_N3A_CHILDLESS_CHECKS=PASS` and exit 0. A build or portable mock test alone is not that evidence. No physical RTX is needed for this Kernel32 test.

## N3-B.1 first source increment: occupied observations

`PrivateJob::inspect_accounting` checks the same held job's lifetime and active
counts and complete PID list against independently retained identities at a
quiescent boundary. It admits at most the fixed two-member fixture (monitor and
worker), rejects short/oversized results, extra/duplicate/foreign members and
failed queries, and never treats ERROR_MORE_DATA as success.
`inspect_live_member` checks a retained noninheritable process handle, PID,
creation FILETIME, specific-job membership and unsignaled state both before
and after the observation. No PID reopen or process launch is provided here.
The caller must retain the actual returned object and establish quiescence;
the observations alone do not prove suspension, a release grant, an external
watchdog, last-close termination or the entire supervisor lifecycle.

The original `qualify_job.py` remains frozen to the historical five-file tree.
Portable qualification tests reconstruct that exact tree from immutable
base64 Git bytes in the sibling `fixtures/n3a_frozen.v1.json`; the evolving
native tree is explicitly rejected by the old helper. The historical fixture
is test data, never a build input.

For the focused read-only API-double test on Linux, from this native directory:

```sh
g++ -std=c++17 -Wall -Wextra -Werror -pedantic -Iapi_double -I. occupied_job.cpp api_double/check_observations.cpp -o /tmp/nw160-observations
/tmp/nw160-observations
```

This compiles the actual occupied observation source against inert controlled
API definitions, not the Windows SDK or real kernel. The normal MSVC build
uses only the Windows SDK. The remaining creation-time contained launch,
exact pair/resume ownership, arbiter/guard, watchdog and actual normal and
last-close fixtures are not implemented by this increment. Do not execute a
native occupied fixture until the independent external-stop gate is established
and the coordinator authorizes qualification.
