# fr-062: the cube — Nodewerk recreation

Run `the-cube.exe` on Windows 11 x64 with Direct3D 12 and a stereo audio endpoint.
The default Common player presents one 1920 × 1080 borderless window. See the
[native profiles guide](native-resolution-profiles.md) for QHD and 4K UHD
exports and validation. Escape cancels the run. The executable contains exactly one native whole-film
package, with 15 cue programs, the selected B procedural NWAS v4 score, the eight original
title masks and one remake-credit overlay. The production source is
`productions/nw20/the_cube.nwgraph`, openable in Nodewerk Studio.

The three standalone ZIPs contain `the-cube.exe` (1080p), `the-cube-1440p.exe`
(QHD), or `the-cube-2160p.exe` (4K UHD). In all commands below, use the actual
executable name in that ZIP. Use a matching Windows desktop mode and keep its
window in the foreground. The player selects a fitting attached monitor
(primary when it fits) and refuses visible playback if none fully contains
the native client; it never stretches a lower-resolution raster.

For the exact-image check, create a fresh evidence folder and run the paired
fixed ticks on the chosen adapter. For example, from the extracted UHD ZIP:

```powershell
$evidence = New-Item -ItemType Directory ("cube-evidence-" + (Get-Date -Format yyyyMMdd-HHmmss))
& .\the-cube-2160p.exe --verify-native $evidence.FullName
"NATIVE_EXIT=$LASTEXITCODE"
& .\the-cube-2160p.exe
"PLAYBACK_EXIT=$LASTEXITCODE"
```

The first command produces `2962292.ppm` (`c_pre_d`) and `10121165.ppm`
(the paired outro caption), verifies real presents and both caption masks,
and records actual client/backbuffer/output dimensions, monitor fit and
device timings. A run
with `--allow-software-adapter` is physical evidence only if the selected
adapter is in fact a physical GPU; check the logged adapter. The ordinary
run separately exercises WASAPI and natural completion.

`the-cube.exe --verify-assets` checks the single embedded package, its original
film endpoint and the embedded score without starting graphics or WASAPI.
It compares continuous and independently prepared audio at cuts 4 and 5.
For the B build and actual playback look for `NW20_AUDIO_FORMAT=NWAS4`
and `NW20_SCORE_SHA256=edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d`.
The historical A/B audition ZIP is not a player.
On a Windows desktop with the intended adapter, `the-cube.exe --verify-graphics 4`
and `the-cube.exe --verify-graphics 5` render the first global samples for
`c_pre_c` and `c_pre_d`. Omit the index to render the first and last sample
of every scene in the same presenter. Keep the window visible; an occluded
frame is not a pass. These are native frame checks without WASAPI, not
continuous playback. A graphics failure reports
the active cue, phase and sample, plus the shader ID and HRESULT for a
compute-pipeline creation failure.

Surface-map samples are unchanged. Their packed bytes are now read from the
existing typed scene SRV instead of being compiled into large, dynamically
indexed shader constants. Only packages that contain field or height maps
write an NFS version 2 suffix; map-free packages retain version 1. Both the
Python and native readers validate the optional map directory and exact bytes
before upload. Partition scenes write version 3: the same scalar-map
directory (empty when unused) followed by the exact authored split-plane
and child records. The shader reads them through the same SRV, not as
dynamically indexed DXIL literals. The new transport is not itself evidence
of physical playback.

One WASAPI device clock selects every scene-local sample during normal
playback. All pipeline states initialize before audio starts; one window,
device, queue and swapchain remain active. Title/credit pixels are blended
into the same frame after the scene's renderer. A failed presentation or
missed cue cannot report natural completion. The playback clock ends at the
original exclusive sample **10,368,023** (48 kHz), with no separate credit
frame, playback hold, or added silent samples.

The original author sequence and all eight original masks remain in place.
The editable **Remake made with Nodewerk** caption is in the outro at bottom
right, opposite **At the Ultimate Meeting** at bottom left. They share the
original exposure `[9,956,594, 10,285,737)` (about 207.429–214.286 s), including
the same fade. The right caption uses the original bitmap lettering as its
typographic reference and mirrors the left ink margin.

The exclusive endpoint is a transport boundary, not a drawable frame. A
continuous run of the standalone EXE on Windows verifies presentation and
WASAPI audio through natural completion. Check for the natural completion
marker, `visible_cues:15`, `coda:0`, `presentation_end_tick:10368023`,
`closing_caption_presented:1`, zero audio underruns, zero clock discontinuities
and exit code 0. The observed audio clock can pass the endpoint between
render iterations; that reported sample is not an extra authored frame.

For separate fixed-tick native readbacks, a Windows developer checkout can
use the existing `nodewerk-studio-preview` host with the exported whole-film
NWP. Verify the NWP SHA-256 against `cube-build.json` before describing a
capture as evidence of that release. Use 9,956,593 (before exposure),
10,121,165 (both captions visible), and 10,368,022 (last renderable sample):

```powershell
$probe = '.\build\nw08-studio\nodewerk-studio-preview.exe'
foreach ($tick in 9956593,10121165,10368022) {
  & $probe --package '.\build\cube-assets\the_cube.nwp' --tick $tick --width 1920 --height 1080 --capture-dir '.\build\outro-readback' --stats-json ".\build\outro-readback\tick_$tick.json"
  if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
```

This records the shader's 1920 × 1080 RGBA32F output and adapter statistics;
report WARP as software if explicitly used. These fixed-tick readbacks do
not exercise the standalone presentation window or the audio endpoint.

## Rebuild

In the pinned NW-07 Windows build environment, from the repository root:

```powershell
$assets = Join-Path $PWD 'build/cube-assets'
python tools/nodewerkc.py export productions/nw20/the_cube.nwgraph $assets --dxc (Get-Command dxc.exe).Source
cmake --preset nw07-release -DNW_BUILD_AUDIO=ON "-DNW_CUBE_ASSETS=$assets"
cmake --build --preset nw07-release --target nw_cube_player --parallel 2
& ./build/nw07-release/nw_cube_player.exe --verify-assets
```

The exporter does not build or consume standalone scene packages. The
pinned reference title data can be regenerated independently with
`node tools/nw20/title_layers.mjs`.

## Credits and license

Original production and text artwork by Farbrausch. Music: “Sopho” by paniq,
adapted to Nodewerk procedural synthesis. Original project, music and data
are licensed under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
The adapted production data, titles and score are distributed under the same license.
[Source and attribution](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube).

## Comparison with the reference recording

The offline comparison sampled five positions per shot, including both sides
of every cut. It used the CPU film renderer at 64 × 36, composited the source
title masks, and compared the result with the supplied 29.97 fps recording.
Thirteen clear changes of edge structure place the recording's cuts a median
96 ms after their authored ticks. The comparison compensates that capture
offset without changing the production or audio clock. The final change into
the outro has too little frame-to-frame contrast for an independent cut estimate.

The title lettering and placement, camera compositions, central forms and
sequence correspond at the sampled positions. Fine bands in the grid and
the `c_post_e` shell resolve differently at this coarse raster. Seeded and
cellular fields use a filtered mip, and the `c_post_d` camera uses 512 short
arcs. The low-resolution comparison predated the revised outro and cannot qualify
its new lettering, native 1080p detail, GPU pacing or the audio endpoint.
The owner's successful complete RTX 5070 Ti run also covered the previous
ending, not this revised asset. Review the current standalone player again.
