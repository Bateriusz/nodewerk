# Signal whole-film CI proof

A tracked change to the Signal fixture needs the portable contract lane and one
Windows hosted proof. Changes to shared compiler/runtime code also keep their
existing production, authoring, film, and native coverage. Comprehensive plans
include the new proof; docs-only changes and explicit historical deliveries do
not. The embedded lantern recipe does not qualify as a standalone product. A
failed proof does not block a separate job from publishing its already-qualified
ordinary products; it does block the final verdict.

| Owner | Inputs and work | Contents / failure |
| --- | --- | --- |
| Planner | Trusted event and exact checkout/merge/tree; registered graph, score, cue recipe and their fixture inputs; exact job selection | Missing, unexpected, or stale producer result is red before a download. |
| Windows hosted Signal proof | One scope on Windows 2025, the existing pinned DXC/MSVC/SDK/CMake/Ninja action, one local Release build and one native link through the standard compiler command. No legacy Cube or per-cue builds. | Validate actual singleton PE RCDATA/100 against the ordinary export, independently decode it, verify inbox import closure, then run bounded native `--verify-assets` and `--verify-transport`; a scratch copy with a corrupted embedded checksum must fail closed. No archive is uploaded on failure. |
| Final verdict | Immutable artifact ID from the acknowledged successful producer, same run and attempt, same plan, tree and revision. | Independently decode the downloaded EXE and verify the inventory, import closure, compiler and native checks' evidence. |
| Physical / graphical follow-up | Interactive display and audio playback, hardware/backend/readback evidence on a locally supported adapter. | This job proves no WARP/RTX rendering, display cadence or audio-device playback. |

The producer uses the existing player profile and Windows build tooling without
reconfiguring any unrelated shared build. The Windows PowerShell 5.1 proof
invokes three isolated, noninteractive native processes with 30-second limits
for functional completion; this is not a performance budget. Record actual
GitHub job/step times and setup-cache outcomes after the first qualification.
The artifact contains only `signal.exe`, its SHA-256, the compiler receipt, the
bounded checked evidence and the exact-source CI seal.
