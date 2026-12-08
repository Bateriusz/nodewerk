# NW-21 QHD SSAO diagnostic

This is an opt-in comparison, **not** an alternate look, an SSAO removal,
or a qualification of ordinary playback. Normal export uses the fractional
tap correction at QHD and keeps the integer-scale FHD/UHD programs unchanged.
No asset changes or profile fallback are involved.

Use the ordinary Cube CLI export and the same pinned DXC as the baseline:

```powershell
python tools/nw21_ssao_probe.py prepare --profile 1440p --assets build/cube-1440p --dxc $env:NODEWERK_DXC --output build/cube-ao-1440p
```

The tool checks the output extent, authored cue transport, B score, title
atlas, exact packed scene and ordinary schedule. It recompiles both reference
entrypoints and refuses a single byte of drift before preparing these arms:

| Arm | Only changed operation |
| --- | --- |
| baseline | Recreate the original rounded-tap program for c_pre_d |
| bypass | Bypass SSAO evaluation and composition |
| orientation | Replace the tiled orientation lookup with a deterministic native-pixel hash into the same sample bank |
| taps | The corrected ordinary export: keep the baseline orientation; redistribute each authored fractional tap to its neighboring native texels, applying each texel's own normal rejection |

Tap sampling is an exact no-op at the integer-scale FHD/UHD controls.
Any diagnostic change is limited to c_pre_d's AO/Filter DXIL; all other
shader blobs, frame commands and resources stay unchanged. `probe.json`
identifies each original and replacement shader. The opt-in capture uses
2,962,292 and 2,963,092 (one sixtieth of a second later at 48 kHz), both
inside c_pre_d. Hold the raster, configuration, executable and GPU constant
within a profile. No display-resized images are suitable for the comparison.

To compare native PPMs, place them in separate arm folders as
`<captures>/<mode>/<tick>.ppm`, then run:

```powershell
python tools/nw21_ssao_probe.py compare --profile 1440p --captures build/qhd-ao-captures --output build/qhd-ao-crops
```

It records lossless crops, exact regions and RGB hashes, the RMS difference
from the baseline and a phase-locked, high-pass luma measurement at the
orientation-grid fundamental. The statistic is not proof of cause on its own:
it can respond to scene features. Inspect both joins and the surrounding
surface in the images. A candidate must keep occlusion at joins without
introducing edge bleeding, excess noise, or softened detail. If bypass does
not remove the grid, establish the first affected pass before altering any
filter in production. Linux llvmpipe can compare these actual authored shader
passes using a storage-buffer view of the same words; it is not an RTX result.
