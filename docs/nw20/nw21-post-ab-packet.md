# NW-21 Diagnostics 12: uninstrumented AB producer packet

This is the focused follow-up to
[Diagnostics 11](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7404773996).
The ordinary fused player and all shader bytes are unchanged. This archive
contains the previously measured ordinary UHD package and the same four
original split diagnostic DXIL containers, **not** the Diagnostics 11 taps.

## What is checked

At tick **7,273,384**, the old RTX AB discrepancy was fused depth
`409484c8` versus split depth `409484c7` at **(8, 2)**. The second anchor is
view-normal X at (1251, 133), `beb51c2a` versus `3f6c2739`. The instrumented
AB shader erased both differences, so those instrumented records were
refused rather than treated as evidence.

The new probe runs the exact original split producer through its existing
UAV barriers, but does not dispatch the consumer in that prefix. It reads
the actual depth word in UAV 2, **byte offset 123,020**. Two independent
producer-only renders must give the same full eight-word packet. Two
complete uninstrumented split controls, before and after those reads, must
retain all seven selected output words at both witnesses and reproduce
the original RTX differences. On refusal, no packet is presented as
qualified. A valid packet that differs from the split depth is reported,
not filtered out.

The original consumer's pinned DXIL moves the loaded depth word to its
output without arithmetic. If the stored word is already `409484c7`, the
difference is present by the producer boundary. This doesn't tell whether
it originated in hit selection or the producer's depth calculation. A
different stored word requires another transport investigation; it isn't
proof of faulty memory. The WARP control qualifies its own execution only.

The AB six-frame native display gate, including both cuts and re-entry,
is still checked. This packet-only run doesn't collect phase timings and
reuses the previous ordinary timings. No new AA owner capture is needed:
the separate pinned AA arithmetic replay accounts for its RGB witness
without claiming to identify an actual NVIDIA instruction.

## One command

Extract this **new** ZIP to a fresh folder. Use the same 4K desktop and RTX
5070 Ti driver as Diagnostics 11, and keep the window foreground when it
is visible.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Return only the printed `nw21-result-<id>.zip`, even on error. No whole-film
playback, screenshots, frame dumps, audio, or ordinary timing repeat.
