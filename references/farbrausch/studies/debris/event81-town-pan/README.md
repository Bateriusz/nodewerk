# Debris Event 81: the town house at beat 506

This editable standalone Common graph shows **one actual source exposure** of
the opaque town house in Farbrausch's fr-041 Debris. It is not Event 82, a
complete frame reconstruction, an animation, or new footage in the master.

Visuals and direction by theunitedstatesofamerica (fiver2) and Farbrausch.
[Original author files](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris),
[credits](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/debris/release/readme.txt),
[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Adaptation:
coordinates, geometry and camera are translated to Nodewerk, with matte
material approximations and source ambient only. No raw author projects,
textures, music, shaders or footage are redistributed.

Both pinned v14 author projects select Event 81, store 5459 → viewport
5450 → spline 5406, the only active event on [496,536). Only the principal
BuzzTiming=1 file supplies the 196-BPM integer transport: absolute ticks
[7286004,7873585). Tick 7432900 is exactly beat 506, the third source knot
(q=.25, zoom 1.75). It is **not the beginning of Event 81**.

The scene selects 5441 → 5411 → 5389 → 5362 → 19724 → 19717 → 19707.
Four brick walls (19623–26), roof 19632 and three rooftop details (19627–29)
come from actual source cuboids. The complete shape's X/Z midpoint is
(−50,−39); use bottom-Y, true 1.375 origin scale, then +¼ turn about Y and
translation (−56,0,−132), before the reflected X/32 chart. This is not the
placement of the same model under Event 82. The animated direct light,
street, moving foreground, other buildings, original texture response and
other scene layers are omitted, not replaced with guessed motion.

## Reproduction on PR #412 H0887d894

Set REPO to that checkout and K to the directory containing both author
files; run these from this study directory.

    python -B event81.py --repo "$REPO" --inputs "$K" > /tmp/81-exposure.nwgraph
    python -B "$REPO/tools/nodewerkc.py" validate noise-81-town.nwgraph
    python -B check.py --repo "$REPO" --inputs "$K"
    python -B event81.py --repo "$REPO" --inputs "$K" --full > /tmp/81-full.nwgraph

The exposure produced 18 valid nodes, one primary HLSL, no diagnostics.
Stock FHD leaf admission and portable linked emission produced CSMain,
FilmPrepare and FilmRefit (1,344 bytes prepared scratch); no master edit.
At four FHD pixel centers the source occurrence hits at depths 5.49–5.64;
transplanting the neighboring shot's house into this camera yields a miss
and different RGB at all four. That distinguishes the actual occurrence;
it does not establish texture, lighting or entire-frame parity.
Local Linux DXC 1.8 dev 4662-416fab6b compiled the original one-tick
graph into a 42,891-byte **development** NWP and stock inspect --allow-dev
verified it. Release-mode inspection correctly rejected that developer
package. No Windows, RTX, CI or shipping-runtime test was run.

## Unchanged full camera: scalability input, not playable footage

The optional --full emits the same partial geometry with all nine original
Euler/zoom knots, without splitting, dropping or refitting them. Its
camera SHA-256 (original spline bytes) is
615bcd1b012fd633d9a58de563dad86158dceada73680f6226c3a8605e444118.
Stock package compilation rejects it with invalid_film at
tools/film_camera_optics.py:76–80: “camera_optics: layered optics requires
two to eight bounded Hermite keys”. The validate command's parse-level
success is **not** shader admission: it reports zero specializations and
a lowering error. compile-package exits 1 without writing an output.

The standard opaque-film camera dispatch at film_camera_optics.py:135–140
exposes only V1 shake (fixed FOV) and V2/V3 layered optics. V2 shares the
same limit and lacks the zoom lane. V3 requires full normalized phase
(lines 155–178). Base-shot tracks in nw13_scene.py:155–181,522–558,768–793
interpolate position/target, not Euler-Hermite rotation and
continuously varying zoom. No semantically equivalent, unsplit Common
route was found. This is a concrete #417 scalability candidate: preserve
all source knots, bounded numeric envelopes and explicit work accounting.
No admission check is changed or bypassed here. Zero integrated ticks.
