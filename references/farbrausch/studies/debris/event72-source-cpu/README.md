# Debris Event 72 — source/CPU motion study

This standalone study admits the original cropped clock and a selected source-owned scene subset: camera `7713/7704/7693/7672`, rigid cube `7676`, Points `7706/7707`, and four finite road receivers from `13497`. The source window is `[160,176)` beats, or `[2350324,2585357)` at 48 kHz. The presentation range is half-open and starts at zero; `EndInterval` is for terminal inspection, not a rendered frame. The camera, action, actor, receiver, and moving light samples share the same source clock. The previous first/last single-exposure controls and the demo master are unchanged.

The full-density clock test compares all 235,033 playback ticks against independent integer arithmetic; selected frames separately compare camera, cube corners, both moving points, ground seams and original near-camera geometry from both pinned source `.k` files. It also checks malformed owners (including descendants of moving actor/receiver objects) and timestamps, including the exclusive end. The receipt is about actual CPU sampling, not pixel parity on the original renderer. Geometry/material coverage is partial; this study does not supply the original road texture or other missing scene layers.

This is **source/CPU only**. Default graph admission, shader emission/specialization, linked saved and imported compositions, direct scene programs, and the executable package path refuse it. No DXIL, package, native playback, linked master time, visual acceptance, or performance claim. Existing finite-road and ZoomOptics versions retain their normal paths.

Run the focused proof from the repository root with the two source files named in `../event72-first-exposure/derive.py` available locally. No original source files are redistributed:

```sh
python references/farbrausch/studies/debris/event72-source-cpu/check_cpu.py \
  --repo "$PWD" --inputs /path/to/authorized-local-source-directory \
  --graph "references/farbrausch/studies/debris/event72-source-cpu/event72-full-source-cpu.nwgraph"
```
