# NW-20 c_pre_d: seeded fragments with a full pitch orbit

The seventh isolated production reconstructs the source cue `p11/s014`,
beats [128,160), absolute 48 kHz ticks [2,633,149,3,291,436). This candidate
rebases only this shot to [0,658,287) with a silent procedural clock.
No original media, player, media derivative, or raw legacy engine is bundled.

| Pinned source | Ordinary Nodewerk representation |
| --- | --- |
| `p06/s017` splitter store, consumed at `p11/s053` | One compact, finite 2 × 2 × 2 partition with the source seed, scale, and independent preserved clipping model; 2,990 finite cut records. The box is only a trace bound. |
| `p11/s009` pose | Independently animated translation −2t in reflected world X, source 0.17-turn X rotation, 9.34-unit uniform original inner scale |
| `p11/s000` / `s008` | Reciprocal sum, fractional coverage and strict tint, source bias 0.3 + 2t, and the actual separate center drift −5 − 4t in reflected X. The inactive fourth source duplicates the first singular position and adds zero elsewhere. |
| `p11/s013` mode 2 | Target −7t in reflected X, distance 5−2t, full pitch turn with constant yaw 0.0429999977 turns. The source right axis stays transverse; the renderer derives up as right × forward rather than using a fixed world up or adding cuts. |
| `p11/s007`, `s054`, and the named `p06/s031` sky | The shot's two point-light lobes, explicit fog, and inward sky with the source’s black base material |
| `p11/s006` → `s011` → `s005` → `s052` | Additive bloom, then SSAO, then depth of field using a separate quarter-raster depth trace |

The original [camera mode
2](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_demo2nodes.cpp#L65-L77)
and its [Euler
basis](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/base/math.cpp#L440-L458)
preserve a constant camera right-axis despite a complete pitch turn. For the
explicit analytic right-reference mode, the existing shot vector contains
that unit axis; the old default remains ordinary up. CPU camera state and
the emitted prepared camera derive actual up after pose interpolation. In a
separate modeled binary32 linear-key comparison over all 658,287 presented
ticks, 256 sampled intervals limited the angular difference from the ideal
source matrix to 0.000916° and eye position difference to 0.000380 scene units.
This is geometry evidence, not a native player observation.

The same handedness conversion applies to the actual packed cut geometry,
not just camera and translation. Trace in original partition coordinates
with reflected local X and transform the result back. Orthogonal
reflection preserves the plane equation's signed sides and ray parameter;
the selected normal is reflected before its usual inverse-transpose.
Keeping the raw plane and replica order also preserves exact seam
tie priority. Known interior cuts, exterior winding and seam hits are
checked against the independent pinned source-space interval evaluator.

Existing admission limits remain in force. Full-HD work is 4,120,628 of
4,194,304 units, including the independent 130,560 padded depth lanes and
59,097,968 prepared bytes. No lighting, work or crop thresholds were relaxed.
The old target declarations remain registered alongside this new target.
The fragment reconstruction is a source-derived model, not an original
runtime mesh dump. Complete film/audio, original-player visual comparison,
pinned Windows device delivery and physical playback are still open.

Regenerate from a checkout carrying the pinned source submodule with:

```sh
node tools/nw20/splitter_shot.mjs . --check
node --test tools/nw20/splitter_shot.test.mjs
python -m pytest -q tests/test_nw13_film_right_reference.py
```

Source: Farbrausch, fr-062: the cube (2009), chaos, paniq, fiver2, ryg and kb.
Source-derived authored data in this shot is CC BY-SA 3.0 under the
[pinned source license](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube).
