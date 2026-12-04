# The Cube: native output profiles (NW-21)

One editable source, [`productions/nw20/the_cube.nwgraph`](../../productions/nw20/the_cube.nwgraph),
selects one of three native output profiles at export. The scene recipes, cuts,
accepted procedural B score, and the original outro are shared. There is no
extra coda. The transport stops at sample 10,368,023 (exclusive, 48 kHz), not
on a drawable frame at that tick.

| CLI profile | Native extent | Windows download executable |
|---|---:|---|
| `1080p` (default) | 1920 × 1080 | `the-cube.exe` |
| `1440p` | 2560 × 1440 | `the-cube-1440p.exe` |
| `2160p` | 3840 × 2160 | `the-cube-2160p.exe` |

Each program shades its own raster at 16:9. It does not enlarge Full HD
pixels. The original bitmap artwork is sampled directly into each native
title atlas. The closing lines share one exposure and baseline; the right
visible ink margin mirrors the left (59, 79 and 118 pixels in the three
native masks, respectively). The existing Bloom radius is scaled by
raster height; for the two higher profiles the depth-of-field tap positions
(including the near and quarter-depth taps) and the pixel-space SSAO filter
footprint also scale by height with the authored weights unchanged. Relative
framing is preserved; discrete samples are not expected to be byte-identical
to a rescaled historical picture.

## Normal export and build

Use the pinned Windows toolchain. The ordinary export reads the same graph for
all profiles and the same content-addressed compiler cache. These are three
whole-film packages, not individual clip builds.

```powershell
$graph = 'productions/nw20/the_cube.nwgraph'
foreach ($p in '1080p','1440p','2160p') {
    python tools/nodewerkc.py export $graph "build/cube-$p" --render-profile $p --cache-dir build/cube-dxc --dxc $env:NODEWERK_DXC
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
cmake --preset nw07-release -DNW_BUILD_AUDIO=ON -DNW_CUBE_ASSETS=build/cube-1080p -DNW_CUBE_ASSETS_1440P=build/cube-1440p -DNW_CUBE_ASSETS_2160P=build/cube-2160p
if ($LASTEXITCODE) { exit $LASTEXITCODE }
cmake --build --preset nw07-release --target nw_cube_player nw_cube_player_1440p nw_cube_player_2160p
exit $LASTEXITCODE
```

The CMake inputs must be the exported directories; use absolute paths if
invoking CMake from another working directory. Repeated shader sources are
reused only when source, compiler, options, entry point and target match.
The export records actual cache hits and elapsed seconds separately in
`cube_profile_stats.json`; those measurements do not affect deployed package
identity. CMake shares the engine and audio libraries across the three links.

The generic package and immutable-asset limits remain in force. Only the
validated native whole-film output and prepared scratch can exceed the old
64 MiB per-buffer limit, after the reader checks the actual cue schedules,
resource bindings and extents. A declared resource size is not driver usage.
For this production the unaligned largest logical output / prepared buffers
are 33,177,600 / 59,098,288 B at Full HD, 58,982,400 / 105,063,088 B at QHD,
and 132,710,400 / 236,391,088 B at UHD. Allocation alignment, swap buffers,
readbacks, code and device state add to those numbers.

## Qualified exact UHD shader promotion

The unchanged canonical 3840x2160 Cube uses the native shader code qualified
in the [whole-film RTX result](https://github.com/Bateriusz/nodewerk/pull/70#issuecomment-7423650031).
The ordinary export changes only the 17 measured DXIL slots: three
partition DoF depth traversals, the signed-height producer/consumer pair
for the later `c_break` depth pass, and 12 active UHD SSAO filters. The
four previously qualified primary shaders, the `c_break` main traversal
cache, `c_post_c` primary, all resource sizes and scheduling, titles and
score B are unchanged. Full HD and QHD retain their exact prior packages.
Edits to the graph, linked scenes, resource sizes, or frame schedule do
not use this exact preset.

The production pre-upload check pins each replacement to the qualified
entry and compiled bytes, checks all 211 remaining UHD shaders and other
package content, and requires the complete expected Windows package.
The prior diagnostic checked 105 full-display hashes across all 15 cues
and a complete paired playback on the RTX 5070 Ti. That qualification is
for the exact measured shaders, not a general frame rate or scanout claim.

## Native validation and playback

Use a Windows display mode that exposes the complete native profile on one
monitor. The player keeps the primary monitor if it fits, otherwise chooses a
fitting attached monitor deterministically. It does not downscale: it refuses
visible playback if no monitor fits, and does not report a clipped client as
successful native presentation. Package raster, actual client pixels, DXGI
buffers, and desktop visibility are distinct. Keep the window in the
foreground during the playback test.

Run the exact extracted executable with `--verify-assets` first. The fixed-tick
check `--verify-native <existing-output-directory>` runs the embedded package
at 2,962,292 (`c_pre_d`, depth-aware partition scene) and 10,121,165 (both
captions visible). At the second tick the `NW21_CAPTION` checks must pass
for **both** glyph masks in the actual display texture, not just for a
nonuniform picture. The diagnostic does not open audio. Compare the same
ticks across all three captures using native pixels and proportional
landmarks, not an upscaled FHD image. An explicit software-adapter
run is a native Direct3D software check only, not an RTX result.

Then run the same exact executable without diagnostic flags. A complete run
shows cues 0–14 in order, `NW20_PLAYBACK=natural`, `visible_cues:15`,
`coda:0`, `presentation_end_tick:10368023`, `closing_caption_presented:1`,
zero audio underruns and clock discontinuities, and exit code 0. Audio clock
observation can land just past the exclusive endpoint without adding a frame.

Record the package/executable SHA, adapter and driver, internal render/client/
backbuffer extents and monitor fit, GPU timing reports for the two fixed ticks,
and the natural exit lines. GPU timestamp intervals are not player FPS or
desktop cadence. Record engine allocation bytes, fresh DXGI process-local
`CurrentUsage`/`Budget` and dedicated adapter capacity separately when
available; do not infer those numbers from the resource descriptors. Hosted
build/asset checks and portable decoder tests do not establish physical GPU,
WASAPI or unoccluded desktop playback.

For a developer-only software check of the compositor, run
`python tests/nw21_compositor_software.py --dxc PATH --packages DIRECTORY`,
where `DIRECTORY` contains the three ordinary profile export subdirectories
and `PATH` points to the same DXC used to build them. This exercises the real
shader math on Mesa llvmpipe over initialized test pixels and compares both
captions against the real embedded title atlas. It is not Windows presentation
or physical GPU evidence, and is not run in ordinary CI.
