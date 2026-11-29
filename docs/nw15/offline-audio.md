# Offline technical mix evidence

The numbers below come from the full 48 kHz stereo playback-linked NWAS payload rendered through nodewerk's C++ decoder/`PcmStream`, not a separate synthesizer or a replacement soundtrack. Soloing changes only event gain on the muted bus; global shape, keys and clock remain those of the exact source. The WAV and NWAS SHA-256 values reproduce the synthesis independently of scene-render settings. These are software offline observations; they do not establish hardware performance, playback stability, professional sound quality, or an owner listening decision.

| Mix | Frames | Peak PCM16 L / R | True peak (dBTP) | Integrated LUFS | LRA (LU) | Full-scale samples |
|---|---:|---:|---:|---:|---:|---:|
| Latchkey final | 3,552,000 | 12,057 / 13,304 | -7.66 | -25.26 | 8.50 | 0 |
| Latchkey music diagnostic | 3,552,000 | 11,636 / 8,935 | -8.99 | -26.32 | 6.90 | 0 |
| Latchkey effects diagnostic | 3,552,000 | 10,391 / 13,205 | -7.70 | -28.20 | 25.20 | 0 |
| Umbra final | 3,648,000 | 14,720 / 15,895 | -6.28 | -23.72 | 6.50 | 0 |
| Umbra music diagnostic | 3,648,000 | 9,222 / 8,848 | -11.01 | -24.90 | 5.10 | 0 |
| Umbra effects diagnostic | 3,648,000 | 11,931 / 14,639 | -7.00 | -24.93 | 11.20 | 0 |

These moderate listening levels and peak headroom are deliberate: sustained themes leave space for sharp onsets, and B is more active without clipping or normalizing the two worlds to one intensity. No broadcast normalization target is imposed. Concentrating A's effect dynamic range in the short door/arc/reversal beats and leaving gaps between action peaks is intentional.

| SHA-256 | Latchkey | Umbra |
|---|---|---|
| Playback-linked NWAS v2 | `a41b3a5f70ed029059bb4a14457fb41d8d0f2ae600e1c8f6b670a0891a7cca95` | `5e06b9ccae496510d5d2584ead32ac916236b90970cce60d8a6ba08893aba880` |
| Full synthesized stereo WAV | `dc863bdd930382ce7b90b42adddd7dcd2616d561988ad400fd1ee41bacba35a8` | `1af632e3a5616814de27e5df93ebc14ddb144faa054847dc14f163d8a36aef71` |
| Music diagnostic WAV | `f76bc4714cd66bb4e3da99eba0a1f844a5afe44c965287178f29d6fce6b23005` | `bb29837332390e44941db25082111e8f6278ea315b564174252171de0ec6791c` |
| Effects diagnostic WAV | `30bc97f08676c766c74b1f7cf3eada7e2d3b28fa8ec3b8375e9409ddd9c4108c` | `91efebb2273969d84f0d205b9abf66b21e2d367227037c98bb9840b989ac4ddb` |

A's output frame count is 74 × 48,000; B's is 76 × 48,000. Every effect-bound source note has its exact presentation sample in the independent cue map. A's 39–41.3 s freeze and 44–45.6 s reverse are *visual* action transport; the soundtrack continues deliberately on the presentation clock. Stable sample alignment is not calibrated A/V latency. See the [commands and independent review steps](README.md).
