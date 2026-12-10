# Candytron: editable Bunt opening

This graph reconstructs the source opening `[0,174542)` using the new typed
procedural raster operators. Its two-step source-ordered quad subdivision,
six GlowRects, nested SRT transforms, camera, point light, ordered materials,
source clock and 1,930 late-color steps remain editable graph inputs.

The source lowers to a closed ordinary raster program: GPU mesh subdivision,
normal/index generation, procedural base images and eight mip levels, one
instance, two ordered RGBA8 material passes and the late output layer. The same
leaf provides standalone lowering and the ordinary film linker. The saved
`candytron-opening.nwgraph` master consumes that exact child in one cue, with
one output, global compositor and marker score. Its ordinary release delivery
replays the source-selected shader roles and includes a separate nineteen-frame
native direct/linked comparison with five derived opening stills. Actual native
results and visual disposition must be recorded before completion. This is not a completed
or visually accepted Candytron remake; development shader compilation does
not establish native rendering or pinned release-toolchain qualification.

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
executable or soundtrack is embedded. The ordinary master uses the existing
neutral 6000-tick sine marker recipe with final duration 174542. This is a
test score and does not establish original music or audio synchronization.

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

## Ordinary editing and export

Open `candytron-opening.nwgraph` in Studio for the whole opening or `bunt.nwgraph`
for the editable raster leaf. Both use the same source controls; the whole
film keeps the shared audio clock and performs its one final Present.

From a qualified Windows Nodewerk SDK/toolchain, run
`./build.ps1 -Sdk <sdk-root> -Output <output.exe>`. The script invokes ordinary
`nodewerkc export`; it introduces no separate player or embedded child package.
The enrolled release archive includes the master, child, marker score and
these build instructions. Mixed raster delivery currently requires Full HD.

`fixtures/release-samples/candytron-bunt-mixed` contains the separate ordinary
A/SDF/B/A diagnostic. Its A graph is byte-identical to this child. B changes
only two declared mesh/image controls, and the unchanged SDF neighbor preserves
the established compute path. This diagnostic is not another Candytron scene.
