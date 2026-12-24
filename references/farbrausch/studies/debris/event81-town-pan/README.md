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

## Standalone nine-knot camera candidate (V4), not a whole scene

The standalone V4 graph `noise-81-full-camera.nwgraph` emits the same
partial geometry with all nine original Euler/zoom knots, without splitting,
dropping or refitting them. The original source spline SHA-256 is
`615bcd1b012fd633d9a58de563dad86158dceada73680f6226c3a8605e444118`.
The historical V3 proposal was refused because V3 admits at most eight
knots; do not treat parse-level success on that proposal as shader admission.
The original one-tick control remains unchanged.

The new private candidate uses the exact Event81 integer Buzz q16 source
clock on [7286004,7873585), eight segment coefficient rows (1024 B of
literal data), no Shaker, and one existing FilmPrepare to calculate the
prepared tangent used by CSMain. It has no new FilmRefit camera role and
does not alter old optic variants. The full V4 leaf intentionally cannot
enter a composition at all, even if its declared length fits a clip:
the saved graph, imported production and direct scene-program routes
reject it, including an in-range crop from local tick 1. This is not a
request to lift this restriction or an implied future product activation.

This correction is explicitly **source/CPU-only**. The production compiler
routes both older and V4 optics through the typed role discriminator and
verifies every V4 role byte against the pristine source independently
lowered from the admitted owner and raster. A well-formed V4 still refuses
all executable package output before DXC or publication. Native tick-range
qualification is separate; no fallback camera frame is emitted by a supported
V4 executable, since there is none. The notes/receipt from the superseded
private DXC experiment are not validity evidence for this corrected arm.

The bounded combined check through the genuine standalone compiler and
independently authored integration guards uses `check_full_camera.py`.
It verifies all 27 knot-adjacent samples and runs the integer selector
through the entire interval, keeps the exclusive final knot inspection
separate, and refuses negative, coerced, Boolean and exclusive ticks through
the actual public CPU camera and FrameOracle entry points. Both V3/V4 mix
directions, a same-marker altered clock and aperture, and a wrong role owner
are refused. A genuine V3 pair reaches the DXC sentinel unchanged and no DXC
is invoked. Saved/imported/direct link refusals are checked at the actual
entry points, including a numerically admissible local-start-1 crop.

Run with an isolated exact checkout containing the source-only compiler and
linked-guard companions:

    python -B check_full_camera.py --repo "$REPO" --inputs "$K" \
      --graph noise-81-full-camera.nwgraph

The unique direct-light animation, other geometry, original sky/material
response and further rendering evidence remain separate. Zero master
ticks are added by this camera-only increment.
