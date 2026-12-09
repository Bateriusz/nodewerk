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
