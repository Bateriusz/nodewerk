# Candytron: editable Bunt opening

This graph reconstructs the source opening `[0,174542)` using the new typed
procedural raster operators. Its two-step source-ordered quad subdivision,
six GlowRects, nested SRT transforms, camera, point light, ordered materials,
source clock and 1,930 late-color steps remain editable graph inputs.

The current first implementation increment provides source admission and the
geometry reference. Native generators, ordinary standalone and linked export,
readback and visual disposition are still being implemented in the same PR.
It is not a completed or visually accepted Candytron remake. The exporter
currently rejects this new executable path explicitly.

## Source and changes

Authored values derive from Farbrausch Candytron's
`genthree/data/candytron_final_064.csl` at
`farbrausch/fr_public@8c8f82c2ae01133370e649bbc05916e7aceecadd`.
The [source data](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/LICENSE)
is licensed CC BY 3.0. Credit Farbrausch and the source contributors.
Source-derived material/color/clock parameters have been translated into
Nodewerk's editable graph. The topology adaptation retains the GenThree BSD
notice in `tools/nw06_raster_mesh.py`.

The original text requests Arial `030` at Q16 position `(0x08d7,0x1999)`,
width `0x3de8` and signed height `-0x403d`. This graph substitutes freshly
authored polygon contours, with explicit placements and fixed 4×4 coverage.
The contours are original to this reconstruction, use no font file, and are
a disclosed visual approximation. No original bitmap, font, release
executable or soundtrack is embedded. A future ordinary master uses a neutral
marker score, which does not establish original music or audio synchronization.

The source CSL color literal compiler expands each channel by eight bits;
its material float conversion therefore divides channel codes by 256. The
point-light implementation separately exchanges the first and third color
components. The graph records those actual consumer values. These are not
silently replaced by generic RGB/255 light values. The inherited late layer
retains its independently established RGB-code/255 semantics.

The original 4:3 image is centered in 1920×1080 with viewport
`(240,0,1440,1080)` and black side bars. This is a declared framing choice,
not an unrecorded widescreen camera change. Physical moving playback,
hardware performance and later Candytron scenes remain separate unfinished
claims.
