# NW-21 Diagnostics 11: pinpoint the UHD primary mismatch

This is an optional diagnostic, not a shipping shader change. It follows
[Diagnostics 10](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7403439029)
and the [targeted reviewer assignment](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7403456453).
It uses the exact unchanged ordinary UHD package, the four pinned Diagnostics 10
split DXIL blobs, and the prior ordinary timing receipt. It does not repeat
ordinary timing or full-film playback.

| Cue / tick | Native selected pixel | Original fused → split word |
|---|---:|---|
| `c_post_aa` / 6,888,904 | (14, 0), red | `3ea10769 → 3ea1076a` |
| `c_post_ab` / 7,273,384 | (1251, 133), view normal X | `beb51c2a → 3f6c2739` |
| `c_post_ab` / 7,273,384 | (8, 2), depth | `409484c8 → 409484c7` |

A cue that passes all six native display hashes, including both cut boundaries
and re-entry, gets split phase timestamps. A failing cue gets one diagnostic
capture of the selected witnesses instead. The physical capture first checks
that it reproduces the original bits at the original coordinates and then
requires all seven final words from **both** instrumented arms to match their
corresponding uninstrumented samples. It also checks that logging did not
change the actual raw producer packet or the sampled producer record across
renders. A refusal returns diagnostic status, not a trustworthy tap.

For **AA**, the input tier compares the true object/tint, world position,
world normal and camera eye used by direct shading. The original consumer
DXIL does not evaluate a ray for shading; its ray/projection tap is a new
diagnostic reconstruction, not a live input to the old red calculation.
If genuine direct inputs agree, a separately gated tier exposes source red
arithmetic, from base and lighting through fog. Adding a store can affect
floating-point lowering. These are observed intermediates of the instrumented
program, not a disassembly of the original GPU machine instructions.

For **AB**, the samples contain fused selected-hit words, split producer words
before stores, the actual stored packet from a separate uninstrumented
producer-only prefix, and split consumer words read from the packet. The
original split consumer forwards the loaded depth word directly. The
transport does not carry unprojected distance; that field is valid only for
the fused and producer records. Camera basis words help distinguish a
world-normal disagreement from a final view-space conversion.

Hosted Windows WARP separately checks its own captured control inputs on the
top 136 native rows, including the AB normal witness. It cannot reproduce or
qualify the original RTX observation and it does not replace the full display
gate. The PR author reports the exact hosted result separately.

## One command

Extract this **new** ZIP to a fresh folder. Use the same 4K desktop and RTX
5070 Ti driver as Diagnostics 10; keep the probe foreground when visible.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Return only the printed `nw21-result-<id>.zip`, even on error. It contains
receipts and selected bit patterns, not screenshots, audio, or full frames.
