# Event 19: moving the original Gen12 closing credits

This is an editable **motion asset**, not a rendered text strip. The three
`recipe` objects in [endscroll.affine.json](endscroll.affine.json) are
ordinary Nodewerk affine version 2. They preserve the lifetime of the
**single** source event [512,592); the cuts at 544 and 576 only bound the
integer clock multiply on the consumer. There are no added master shots,
blank layers or invented glyphs.

From the repository root, using the [licensed final project][project]:

```sh
python references/farbrausch/studies/theta/visual/late/credits/end_scroll.py references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k
```

This checks the asset with the stock reader and evaluator. Add `--write
fresh.json` to regenerate the three editable recipes. The checker reads the
original adjacent Print → Transform → Simple Viewport → Event → Store and
the named root input, not a reconstruction from a recording. The event's
source position uses X=0, Z=12.75, and Y=−8.520000457763672 plus
26.15999984741211 times **local event time**. The store replaces serialized
Y; it does not add another 1.69. For each cut the clock retains the
quotient **and** remainder of the absolute source tick. 128 beats is a
power of two. A second linear key at exactly 5/8 gives the original
division by 80 beats, with binary32 rounding: integer phase stays below
2²⁴; scaling by 2⁻²³ is exact before the division by 5/8. This avoids
resetting the scroll at a cut or approximating 1/80 with a rounded speed.

| Absolute sample | Y (binary32) |
| ---: | ---: |
| 10685218 | −8.51999568939209 |
| 11353044 | 1.9440040588378906 |
| 12020870 | 12.408004760742188 |
| 12354782 | 17.639989852905273 |

## What is and is not visible evidence

Four of the fourteen original rows are empty. In the pinned player's
Print interpretation, each nonempty row starts at X=0 and has a unit-high
quad band centered at Y minus the zero-based row index. Its own fixed
uncleared perspective viewport is distinct from the moving ring camera.
For an unmasked 16:9 working viewport, row 0 vertically intersects the
frame on [10739346,11718605) and row 13 on [11569023,12354783). The tool
reports all ten windows and checks both sides of their boundaries. These
are **vertical quad** tests, not visible, fully contained, or illuminated
pixels: glyph shape, horizontal advance, overdraw and final fades matter.

The saved Print uses page 1, unit size and zero spacing. The missing sixth
word is the editor's default zero radius. The source 512² atlas is generated
from a black Flat + white BitmapText, merged into the white Flat with the
ALPHA operation. The material takes texture alpha. Here BitmapText does
not embed a font atlas or metrics: the pinned GDI implementation requests
regular Arial (empty face string), 2048² scratch DIB, font height −256,
width 0, PROOF_QUALITY and 4×4 downsampling. Dynamic ABC widths and
`tmHeight` govern layout. The requested character range does **not** contain
ampersand or hyphen: their glyph widths and advances are zero; do not
invent visible substitutions. A different Arial revision or another
sans-serif face is not proof of the original glyphs. No font files,
unqualified atlas, glyph artwork or transcribed credits are committed.

Next: with an independently qualified original GDI metric/coverage
capture, recover the actual per-glyph UV quads and alpha before seeking
master integration. No CI playback, device run, sound or historical EXE
pixel parity is implied.

[project]: https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta
Original [Print implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/geneffect.cpp#L503-L805), [BitmapText](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genbitmap.cpp#L2219-L2491), and [event clock](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L696-L707).
