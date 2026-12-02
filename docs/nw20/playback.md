# fr-062: the cube — Nodewerk recreation

Run `the-cube.exe` on Windows 11 x64 with Direct3D 12 and a stereo audio endpoint.
The Common player presents a 1920 × 1080 borderless window. Escape exits.
The executable contains the fifteen procedural scene packages, the accepted
editable score compiled to NWAS, and the eight grayscale title masks.
`the-cube.exe --verify-assets` checks the embedded packages and the silent
tail without starting graphics or audio.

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
