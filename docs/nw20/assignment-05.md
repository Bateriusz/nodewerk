# Assignment 05: credit in the source outro

The active graph is `productions/nw20/the_cube.nwgraph`. `remake_credit` is
an editable `nw.film.title_mirror` attached immediately after `title_7`. Its
`previous` edge is the shared source of timing, both fade edges, vertical
placement and bitmap scale. Changing the left title timing moves both; the
original layer and the preceding author-name order are unchanged.

The original exposed bitmap reads **at The Ultimate Meeting 2OO9**, from
`txt_cr_5.wz4tex` (`c_txt_cr5`); it is not replaced or reset. Both titles are
white and use the same smoothstep/8-bit alpha curve during `[9956594,10285737)`
at 48 kHz, with fade values 0.1 and 0.9. Full HD artwork uses the original
fractional vertical sampling phase and baseline. The nonzero left ink starts
at x=59 and the right ink ends at x=1861 exclusive, giving 59 pixels of
visible margin on each side. The original bitmap has letter descenders, so
the bottommost visible pixels need not be at the same row.

The original WZ4 text uses DIN 1451 Engschrift, normal weight. The pinned
Farbrausch release explicitly does not ship the font file under the asset
license. This production uses only the attributed CC BY-SA 3.0 released
bitmap artwork and adaptations in `productions/nw20/outro-glyphs.json`. The
right caption reuses the actual original raster forms where available;
`b` is mirrored for `d`, and the two absent capitals `N`/`R` use the original
`M` stems / `O` bowl plus matched diagonal strokes. These three forms are
reconstructions, not claimed bit-identical output from the unavailable font.
The subset allows editing using its included characters; other text needs
additional appropriately attributed glyphs. Do not fetch a font during export.

NW-21 extends this same subset for the visible **4K RTX Remake (2026)**
caption. It samples `T` and `2` from the original outro and `0` and `6`
from the original fr-062 title, with the existing 2:1 reduction for the
latter. The new `4`, `K`, `X`, and parentheses are deterministic matched
bitmap adaptations, not output from an installed font. The previous glyphs,
reference masks, inherited fade and native mirrored margins remain intact.

Regenerate the subset from a pinned `fr_public` checkout (`8c8f82c2…`) with:

```sh
python tools/nw20/reconstruct_outro_glyphs.py \
  --reference-dir references/farbrausch/fr_public/altona_wz4/demos/the_cube \
  --output productions/nw20/outro-glyphs.json
```

The score bytes, 15 cue boundaries and original closing shot end are
unchanged. The active graph no longer requests a coda. Its last renderable
sample is 10,368,022 and its exclusive endpoint is **10,368,023**. The
remaining 82,286 samples after the paired titles fade are part of the original
outro, not an added hold. Historical valid coda-bearing packages remain
readable in the general transport; the current Cube delivery gate requires
zero added coda samples and rejects a dedicated extra presentation block.

The optional offline evidence helper uses the ordinary package's exact CFA1
mask bytes over the actual authored scene at 1920×1080 with the shared CPU
FrameOracle, not rescaled images or made-up background. It captures the sample
immediately before both captions, their shared visible midpoint, and the last
renderable sample. It cannot certify Windows presentation, live WASAPI natural
exit, GPU pixels or optical equivalence to the original. For the native
fixed-tick evidence path see [playback.md](playback.md). No full CPU rendering
was added to ordinary CI.

```sh
python tools/nodewerkc.py export productions/nw20/the_cube.nwgraph build/cube-assets --dxc PATH_TO_PINNED_DXC
python tools/nw20/outro_evidence.py --package build/cube-assets/the_cube.nwp --output build/cube-outro-evidence
```

For developer DXC, append `--allow-unpinned-dxc` to the ordinary CLI command and
`--allow-dev` to the offline evidence command. Do not relabel those images as
Windows captures. Brightness comparison remains deferred.
