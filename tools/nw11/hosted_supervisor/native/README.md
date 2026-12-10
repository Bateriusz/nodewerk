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

## Fixed worker body (N3-B.1; no occupied launch)

`nw160_fixed_worker` is an isolated static library, not an EXE or an arbitrary
command runner. Its only inputs are one of two fixed modes and the two borrowed
event handles. The future monitor must create distinct, dedicated, initially
nonsignaled **manual-reset** events, pass exactly their allowlisted handles,
and retain and close them according to their respective ownership roles. The
child needs SYNCHRONIZE on both and EVENT_MODIFY_STATE on readiness only.
Numeric aliases and distinct handles of the same object are rejected. The
worker signals readiness and waits once on unblock. A normal release is
distinct from an erroneous unblock in the last-close control, expiration of
the normal wait, a voluntary last-close exit or a fixture error. No thread,
process or job is opened, created, resumed, stopped or closed by this body.

A voluntary last-close exit requires a successful finite unsignaled wait and
at least 20 seconds on the worker's monotonic clock. Early timeout, invalid
clocks or overflow are errors, never evidence of job termination. The
worker's floor is only its own safeguard: the external arbiter must use **its
own pre-release observation**, not the readiness timestamp, to compute the
conservative earliest voluntary exit; compare retained process observations
within that floor and the original arm deadline. An exit code alone is not
proof that the job killed the worker, even if it is not one of these codes.
There is no occupied entry point, external stop, automatic execution or
hardware qualification in this increment.

To exercise the exact source's Windows API calls with controlled values
on Linux (no Win32 or real elapsed-time evidence), from this directory:

```sh
g++ -std=c++17 -Wall -Wextra -Werror -pedantic -Iapi_double -I. fixed_worker.cpp api_double/check_fixed_worker.cpp -o /tmp/nw160-fixed-worker-check
/tmp/nw160-fixed-worker-check
```

## Returned process/thread pair (N3-B.1; no creation or release)

The standalone `nw160_returned_pair` library takes sole ownership of the exact
`PROCESS_INFORMATION` returned by a successful fixed fixture creation. A
successful transfer clears the caller's slot. A malformed return or nonfresh
owner leaves the caller's slot alone; the creator must account for its own
unresolved handles. Never pass partial results of a failed/interrupted call.
The type cannot authenticate the origin of arbitrary supplied handles: the
creator must supply the original record without reopening by PID or TID.

`inspect_live` checks the held primary thread and its process relationship and
reuses the existing held-job check for the original process, expected creation
time and specific membership. The zero-time waits bracket observations, not
an atomic snapshot, proof of suspension, or permission to resume. The owner
has no raw-handle getter or operation that can start a thread. Record both
explicit close results even on failure. Subsequent close or destruction never
retries a numeric handle. Destructor cleanup is a fallback, not evidence.

Portable source check (Linux, from this native directory):

```sh
g++ -std=c++17 -Wall -Wextra -Werror -pedantic -Iapi_double -I. returned_pair.cpp occupied_job.cpp api_double/check_returned_pair.cpp -o /tmp/nw160-returned-pair
/tmp/nw160-returned-pair
```

This uses an inert job factory and SDK doubles with the actual pair and
membership source; it does not call the Windows kernel, create a process,
qualify a disposable stop authority or establish actual cleanup on Windows.

## Fixed worker event owner (N3-B.1; no attribute installation or launch)

The standalone `nw160_fixed_events` static library prepares **only** the
ready and unblock events for one fixed worker. Both are fresh, unnamed,
manual-reset and initially nonsignaled. Only the worker ready handle and the
monitor unblock handle have event-modify access; the opposite handle of each
pair requests synchronization alone. Only the worker handles are inheritable.
The source checks flags, matches each duplicate to its original, rejects
crossed roles, and observes both events with zero-time waits. These readbacks
do not measure the granted access mask; the exact create/duplicate requests
are covered by the source controls.

The owner cannot be copied or moved, has no external handle input or getter,
and cannot signal, launch or resume. Its private two-slot worker array is
stable for a future creation-time allowlist; it is **not** an installed
HANDLE_LIST or JOB_LIST. Use only in the dedicated single-threaded monitor
without concurrent process creation or outside handle access. Future creation
must retain backing and job/endpoint ownership through attribute-list
destruction, dispose of monitor-local worker copies before grant, and establish
actual containment independently. Do not execute an occupied fixture.

Preparation is one-shot. On refusal, known handles are closed once, preserving
the operation failure separately. Repeated close returns the original per-slot
receipt; an ambiguous outcome is never retried. A failed duplicate output is
not consumed. Closing known handles by itself does not prove complete cleanup
of an interrupted OS operation, or anything about a future worker.

Linux source control from this directory (inert doubles, no Windows evidence):

```sh
g++ -std=c++17 -Wall -Wextra -Werror -pedantic -Iapi_double -I. fixed_events.cpp api_double/check_fixed_events.cpp -o /tmp/nw160-fixed-events
/tmp/nw160-fixed-events
```
