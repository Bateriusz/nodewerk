# fr-062: the cube — Nodewerk recreation

Run `the-cube.exe` on Windows 11 x64 with Direct3D 12 and a stereo audio endpoint.
The Common player presents a 1920 × 1080 borderless window. Escape exits.
The executable contains the fifteen procedural scene packages, the accepted
editable score compiled to NWAS, and the eight grayscale title masks.
`the-cube.exe --verify-assets` checks the embedded packages and the silent
tail without starting graphics or audio. On a Windows desktop with the
same GPU as playback, `the-cube.exe --verify-graphics 4` initializes the
embedded Common `c_pre_c` package and presents its first frame without
opening an audio endpoint. Omit the cue number to check all 15 cues
independently. Keep the window visible; an occluded/no-present frame is not
a pass. This does not test preloading or continuous playback. A graphics
failure reports its actual cue, phase, and tick, plus the shader ID and
HRESULT for a compute-pipeline creation failure.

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

The WASAPI device clock selects both the primary scene and its local sample on
every frame. The next scene initializes in a second hidden presentation window.
Only the continuous film score goes to the endpoint. After sample 10,368,022
the player displays “Remake made with Nodewerk” on black for 96,000 silent
samples. Title positions, masks, compositing and smooth fades follow the
original Layer2D and Clip nodes. The original title font is absent from the
reference release; the eight published intensity maps preserve the lettering.

## Rebuild

In the pinned NW-07 Windows build environment, from the repository root:

```powershell
$assets = Join-Path $PWD 'build/cube-assets'
python tools/nw20_player_assets.py --out $assets --dxc (Get-Command dxc.exe).Source
cmake --preset nw07-release -DNW_BUILD_AUDIO=ON "-DNW_CUBE_ASSETS=$assets"
cmake --build --preset nw07-release --target nw_cube_player --parallel 2
& ./build/nw07-release/nw_cube_player.exe --verify-assets
```

The exporter also accepts `--native-root build/current-production` to reuse
the verified Common packages produced by CI. Regenerate the title masks from
the pinned reference with `node tools/nw20/title_layers.mjs`.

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
arcs. The low-resolution comparison cannot qualify native 1080p detail, GPU
pacing or the audio endpoint. Those checks require watching the complete player.
