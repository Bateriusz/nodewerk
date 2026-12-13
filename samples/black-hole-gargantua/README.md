# Black Hole Gargantua: The Near Side of Darkness

A 7:32.127354 procedural expedition. After an approach through a glowing disk, Aster crosses the foreground and falls into a faster inward orbit. The view moves beneath the disk and into an imagined recursive chamber before emerging into open space again. Fifteen camera scenes use one sample clock, one soundtrack and one compiled Windows player.

[Editable composition](black-hole-gargantua.nwgraph) · [Creative brief and provenance](PROMPT.md) · [Visual and technical evidence](evidence/README.md)

The earlier owner-tested R4 is a historical comparison, not a source dependency: [fixed benchmark and old captures](https://github.com/Bateriusz/nodewerk/tree/77ac2bf40393d086c525b45862b04eb82efdbde4/samples/black-hole-gargantua/evidence), [R4 Windows build](https://github.com/Bateriusz/nodewerk/actions/runs/47619547205/artifacts/15975500609). The current version deliberately abandons the old single shallow composition. Its own five-second locked view is 75.100–80.100 s. Both comparisons use an active 16:9 picture; this edition is not a pixel match of the earlier evidence.

## Open, edit, rebuild

Use a Nodewerk SDK with the standard whole-film exporter, direct linked-child authoring and [NW-36 ordinary film media](https://github.com/Bateriusz/nodewerk/issues/100). From this directory in the Windows release developer shell:

```powershell
.\build.ps1 -PrepareOnly
python ..\..\tools\nodewerk-studio gui --graph .\black-hole-gargantua.nwgraph
.\build.ps1 -Dxc (Get-Command dxc.exe -ErrorAction Stop).Source -VerifyReference
& .\build\black-hole-gargantua.exe --verify-assets
& .\build\black-hole-gargantua.exe --verify-transport
& .\build\black-hole-gargantua.exe
```

Preparation stages unchanged NW-25 controls next to the graphs; it will not overwrite a divergent edit. A downloaded editable ZIP already contains the peers. Set `NODEWERK_SDK_ROOT` to an appropriate SDK to rebuild a detached copy. Underneath the script is one ordinary command, `python <SDK>/tools/nodewerkc.py export black-hole-gargantua.nwgraph build/black-hole-gargantua.exe --dxc <pinned-dxc.exe>`. No generator, sample-specific renderer, texture, recording or network resource is needed while playing. The EXE contains one integrated package, not 15 per-shot binaries. The visuals are an original authoring project; release audio uses the owner-approved procedural NW-25 controls. No reference recording, listening FLAC, video, borrowed artwork or generated capture is read as a runtime asset.

Open a linked child to edit it, save it to the same path, then reopen the parent:

| Source | What it owns |
|---|---|
| `black-hole-gargantua.nwgraph` | Ordered three-act clip lane, one 48 kHz clock, one exact score. |
| `horizon.nwgraph` | Shots 1–8: actual exterior cameras, ring craft and its world-space orbit, shadow and apparent lensed arcs, true emitting and absorbing disk/halo declarations. |
| `labyrinth.nwgraph` | Shots 9–13: three levels of recursive constructive voids, inset conductors and separate camera path through the actual negative space. |
| `afterlight.nwgraph` | Shots 14–15: outward camera sweep and final wide exit through the same kind of 3-D plasma field. |
| `gargantua.song.json` + 19 editable controls | Existing [NW-25 source](../../productions/nw25/README.md). Score SHA-256 `55eecdf5cfba90c80644f193dfde3a5579e6787ba1c6e93104cb6fc93b5b90b8`. |

For actual visual changes, edit the typed geometry nodes and the `film` operator's scene/production fields. The ring radius, material and lights, camera pose/FOV, plasma density/absorption/emission/noise and fractal cavity dimensions all affect the actual compiled scene. The palette and fog are not painted image layers.

## Why this has depth

Two bounded volumes occupy real world annuli with nonzero thickness. The inner warm plasma and broader reddish haze overlap; procedural density is advected through them. Their emission and extinction are integrated along the primary ray before tone mapping and stop at ordinary opaque geometry, including the shadow and spacecraft. A camera that looks along the plane accumulates a different optical path from one looking into or out of it. These are participating media, not sequences of opaque flat toruses. Spatial emission, absorption, layer shapes and the relative illumination are design choices, not a model of measured accretion data.

The brighter and fainter apparent images of the far-side material are separate thin, nonuniform curved surfaces around the dark shadow. Their orientation and width are keyed to the authored observer's path; the near volume can obscure them and genuine geometry can occlude them. Changing the cameras does not automatically regenerate those separate optical keys. This is a geometric envelope approximating the appearance of lensing. It does **not** solve geodesics, Kerr spin, relativistic beaming, polarization, scattering or lens background stars. A compact full-disk far-side lens cannot be inferred merely from RTX capability.

Aster is an original open structural ring, offset observation cell, panel and fin banks, dark bus and distinct guide lights. Its size is fixed: the 4.5-second world-space arc tightens and speeds up. Measurements use the normalized authored scene's metres and seconds, not an astrophysical scale or orbital model. It is not a model of the film's spacecraft. The inner act depicts a fictional recursive structure, not the physical inside of a black hole. It starts as one object, shows smaller physically carved apertures, then travels through a real open corridor whose near beams and far lattice occupy distinct depths. Each level of its base cube removes three orthogonal negative lattices at 3:1 scale. The outer bounds are curved, and secondary cells reuse the same signed field at smaller world scales. Curved copper and ceramic apertures, orange conductors and cold light trace different sides of the actual cavities.

## Picture and score

| # | Start | Scene | Motion, geometry or perspective |
|---|---:|---|---|
| 1 | 0.000 s | Distant Bloom | Advance toward an initially small silhouette and foreground grains. |
| 2 | 22.500 | Above the Plane | Reveal vertical thickness and warmer inner plasma from an oblique high camera. |
| 3 | 49.150 | The Far Image | Move across the far-side apparent arcs and dip toward the plane. |
| 4 | 75.100 | Cold Eclipse | Lock the camera for five seconds, then start a small outward roll of the path. |
| 5 | 98.700 | Ember Skim | Oblique skim with near volume and sharp differential parallax. |
| 6 | 128.200 | Aster Mission | Original ring craft enters, briefly crosses the disk and accelerates into orbit. |
| 7 | 152.250 | Chasing the Wake | Switch to a farther banked view of the moving front and back edges. |
| 8 | 185.500 | Underside Return | Look from beneath, crossing the line of sight toward the opposite rim. |
| 9 | 217.600 | Outer Fold | Wide approach to the rounded recursive object. |
| 10 | 235.300 | A Face Opens | Close the distance and read aperture families on the front and side. |
| 11 | 264.600 | Nested Throat | Accelerate through the opening; smaller cavities and edge details resolve. |
| 12 | 287.200 | The Recursive Floor | Look off-axis from within: cold nested facets and hot conductor recesses. |
| 13 | 315.750 | White-Copper Core | Traverse the real floor line and the last moving layers of the tunnel. |
| 14 | 348.350 | Breach to Open Space | Return near the disk before pulling into a high far-side panorama. |
| 15 | 400.900 | Last Light | Recede until the disk is small against a sparse star field. |

In the fixed five-second Cold Eclipse, the actual warm inner and outer stream shapes turn at 32°/s and 27°/s, respectively. Their differential motion is separate from the bounded advected medium. The camera and its optical properties do not change in that window.

Cuts are on measured short-window rising features in the exact procedural score. This is not a BPM or instrument-transcription claim. The film ends naturally on exclusive sample **21,702,113** with no coda, mute tail or reused recording.

## Verification and performance boundaries

`python project.py check black-hole-gargantua.nwgraph` admits all three linked films, checks the exact score and scene cut ledger, validates the canonical window, measures the ship motion from its full world transforms and checks actual signed distances in the fractal. The ordinary test suite also saves edits through Studio and reopens the parent; it proves an editable work rather than a static render.

Use the stock Common D3D12 FL12_0/SM6_0 release. Its finite scene bounds, shared SDF definitions, prepared Common BVH and bounded participating volumes avoid per-shot EXEs or unbounded ray work. The native volume cost is bounded separately from opaque geometry; having GPU DXR capability does not automatically optimize noise integration. A physical measurement plan and clear limits are in [the evidence notes](evidence/README.md). No unmeasured RTX frame-rate or presentation claims are made here.
