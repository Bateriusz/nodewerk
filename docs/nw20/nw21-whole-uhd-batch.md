# NW-21 whole-demo UHD diagnostic

This is a separate, checkout-bound diagnostic, not a production replacement.
It measures the existing native 3840×2160 renderer at selected slow and fast
points in **all 15 cues**. The original three production profiles, accepted
artwork, caption, score B, schedules and package are unchanged. The
diagnostic EXE embeds the exact prior ordinary package and a separate table
of opt-in shader deltas. It does not compile shaders or load modified
packages at runtime.

In a fresh, writable extraction directory, set the same NVIDIA hardware
display to **3840×2160** and keep the demo foreground. Run from Windows
PowerShell 5.1:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-whole-uhd.ps1
```

Return only the printed `whole-uhd-result-*.zip`, even on error. It
contains hashes, receipts and timing logs, not frames or audio recordings.
It may take longer than two full playbacks. Do not run in parallel with
another demo or change display mode during collection.

Three independent groups are tested: order-preserving traversal-stack
reuse in partition DoF depth; the existing exact signed heights retained
for the later `c_break` DoF depth pass; and shared exact 3840 SSAO
normal/AO reads without changing any tap or threshold. Full native RGBA8
hashes are required at boundaries, selected ticks and re-entry before
timing a candidate/cue. Failed cases are reported independently; a
passing cue can still be timed if another cue rejects the same group.
Only groups that pass every affected cue participate in the combined
all-cue parity gate. After that gate, the collector runs one ordinary
and one combined audio-driven playback from the same diagnostic EXE,
tracks all 15 cuts, the outro caption and audio continuity, and computes
per-cue application Present-return p50/p95. These are not scanout or GPU
stages. Separate warmed D3D12 timestamps cover all scheduled passes on
the same adapter and driver, with ordinary runs bracketing candidate measurements.

Fast controls use two warm-ups plus three measured frames; slower points
use two plus seven. No candidate is considered ready to ship based on
local software results, a single GPU sample, or an application pacing
change alone. Local proof distinguishes complete quarter-depth parity
from full final display; native hardware readback is the shipping oracle.

## Build integration

Prepare using the **already exported** ordinary 2160p asset directory from
the same build and pinned Windows DXC. Pass the generated directory to the
existing optional `NW21_PROBE_2160P` target, preserving ordinary assets
and the ordinary pre-upload identity gate. Link only `nw_cube_probe_2160p`.
Seal the linked EXE and run the standalone collector's `-SelfTest` and
`-VerifyBundle` under Windows PowerShell 5.1 before a separate archive
upload. The asset and seal commands do not render or request an audio
endpoint. Do not use `prepare --dev` for delivery: that form exists only
for offline tool/development testing and is explicitly refused by
`seal`.
