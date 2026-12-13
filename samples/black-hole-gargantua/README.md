# Black Hole Gargantua

A single uninterrupted 7:32.127354 flight past an incandescent disk. The camera approaches out of darkness, holds the benchmark view, drops toward the disk plane, crosses the strongest approaching-side glow and retreats with the final decay. The near disk occludes the shadow; the remapped rear disk produces both a broad upper arc and a compressed, fainter lower arc.

**Entry:** [black-hole-gargantua.nwgraph](black-hole-gargantua.nwgraph). **Design:** [prompt and reference](PROMPT.md). **Evidence:** [local verification](evidence/README.md). References are for composition analysis only. All visual geometry, tracks and materials are original. The soundtrack is the selected, authorized [NW-25 procedural score](../../productions/nw25/README.md); the source recording, audition, benchmark imagery, imported meshes, rendered footage and texture samples are not build inputs.

## Open, build, run

From a Nodewerk checkout, open a Windows developer shell with the repository's [pinned toolchain](../../tools/nw01/toolchain-sources.json) and Python. From the sample directory:

```powershell
.\build.ps1 -PrepareOnly
python ..\..\tools\nodewerk-studio gui --graph .\black-hole-gargantua.nwgraph
```

Preparation places the existing NW-25 song manifest and its 19 editable, byte-verified control peers next to the graph. The linked reader deliberately denies absolute paths, parent traversal and symlinks. No second music copy is tracked in Git. For a detached, fully staged sample, set `NODEWERK_SDK_ROOT` to an installed/source SDK with `tools/nodewerkc.py` and use its Studio command. The source closure can be staged in a fresh directory with `python project.py prepare PATH`; do not overwrite a directory containing independent edits.

Normal Windows build/launch **requires [NW-29](https://github.com/Bateriusz/nodewerk/issues/84)**, the general whole-film EXE export capability. The original implementation base only produces an NWP for non-Cube compositions. Until NW-29 is available, the final two commands below cannot be claimed as a passed Windows build or hardware test:

```powershell
.\build.ps1 -Dxc 'C:\path\to\pinned\dxc.exe' -VerifyReference
& .\build\black-hole-gargantua.exe
```

The build script stages source peers, validates this same graph and calls the ordinary public CLI once. It does not generate any visual/animation data, synthesize a replacement arrangement, edit the engine or create separate shot players. The underlying command after preparation is:

```powershell
python ..\..\tools\nodewerkc.py export .\black-hole-gargantua.nwgraph .\build\black-hole-gargantua.exe --dxc 'C:\path\to\pinned\dxc.exe'
```

The existing native **package** and headless Studio acceptance path can be run before NW-29 merges:

```powershell
python project.py prepare .
python project.py check .\black-hole-gargantua.nwgraph
python test_project.py -v
python ..\..\tools\nodewerkc.py export .\black-hole-gargantua.nwgraph .\build\black-hole-gargantua.nwp --dxc 'C:\path\to\pinned\dxc.exe'
```

The release path is Common D3D12 FL12_0/SM6_0. There are no optional RTX, vendor, network or physically simulated light-bending dependencies. Full HD is the sole qualified design raster. Do not assume a frame rate, startup time or QHD/UHD qualification without a real player capture. A Windows receipt, runnable ZIP, performance numbers, and final exact-head reviewer verdicts are not implied by the portable package receipt.

## What to edit

| Source | Ordinary Nodewerk operation |
|---|---|
| `black-hole-gargantua.nwgraph` | `nw.film.clock`, `clip_begin`, `clip`, `title_begin`, `score` and `compose`. One clip, one 48 kHz clock, one score, zero invented title rows, no coda. Studio can edit/undo the clip label and save/reopen the composition. |
| [horizon.geometry.json](horizon.geometry.json) | `nw.geom.sphere` for the one-unit shadow, torus for the narrow boundary and annuli, intersection/translated box to slice far halves and arc sectors, seeded displacements for narrow turbulent ridges. Adjustment example: `rim.parameters.major_radius`. |
| [horizon.scene.json](horizon.scene.json) | Materials, ordinary point lights, transforms, warm/cool emission, two independent rotating plasma families, the camera and authored, integer-tick keys. Adjust the radii, material emission/base colour, `observer` position/target, illumination range or the `inner-phase-*` / `outer-phase-*` keys here. |
| [horizon.production.json](horizon.production.json) | Ordinary film admission settings: no shadows or reflection bounces, single-sample primary rays, restrained radius-one bloom, Reinhard response and `production-v1` Full HD. `horizon.nwgraph` in the historical production JSON is the import name for the typed clip assembled by the composition reader, **not an authoritative second file**. The clip-local song is likewise not read: the outer graph owns music. |
| `gargantua.song.json` + declared peers | The outer graph binds NWAS4 digest `55eecdf5cfba90c80644f193dfde3a5579e6787ba1c6e93104cb6fc93b5b90b8`. Source lives in `productions/nw25/`; do not substitute a rendered file. |

**Studio editing boundary on the initial base:** the clip's geometry and scene JSON are editable typed production peers; edits there feed the official import, preview lowering and export. The ordinary top-level Studio graph editor does not write an independently edited `horizon.nwgraph` back into these JSON peers. Editing a disposable imported child in isolation therefore does not update the production. The [measured reproducer](evidence/README.md) distinguishes this limitation from successful top-level Studio edits. Do not claim a child-operator GUI save merely because a composition can be opened and exported.

## Optical model and timing

The nonrotating 1-unit shadow is addressed in world space. A thin emissive annulus spans radii 1.16–3.52; foreground rays encounter its near side in front of the sphere. The upper and lower image bands share radial order, source palette, center, disk meridian and the far-half cut. Their nonlinear-looking silhouettes arise from different compressed radial mappings, different tilts and real depth occlusion. They are **world-space material-bearing surfaces**, not screen overlays. The boundary enhancement is a distinct much thinner annulus. Arc segments and seeded perturbations break azimuthal uniformity. Two coaxial transform stacks advect the inner and outer flow at different angular speeds; splitting the unwrapped rotation among parent transforms avoids discontinuities at angular wraps. An advected light and an off-axis slower heat source affect the same material surfaces. Sparse point stars are stationary in world space.

This is a constrained geometric approximation, not ray integration in a Schwarzschild/Kerr metric. The shadow is not a measured event horizon, the boundary is not a calculated photon orbit, and the light asymmetry is not a relativistic radiance computation. Camera heights and azimuths deliberately stay within a narrow family; moving freely behind the disk would invalidate the far-image mapping. The generic opaque shading floor produces a very dark gray shadow rather than exactly zero radiance. There is no physical volumetric scattering.

The canonical window is **73.700–78.700 s**, `[3537600,3777600)`: 120 frames at 24 fps and 2,000 ticks/frame. Fixed position, target, FOV and up. Perspective sphere diameter is `tan(asin(radius/distance))/tan(verticalFov/2)` of the frame height. On the authored camera this is 28.0000% and inclination 6.5000°. The tracked hot sector transforms by +160.0000° between the start and end boundary. Captured frames 0 through 119 span 158.6667°; the interval spans the full 160°. Outer filaments move at 78% of inner speed.

| NW-25 time / sample | Camera and flow |
|---|---|
| 0 s / 0 | Distant oblique opening, low elevation; stars drift with the approach rather than orbiting with the disk. |
| 35.0 / 1,680,000 | First approach: narrow the stand-off, brighten approaching-side material. |
| 73.7 / 3,537,600 | Canonical near-edge-on view; hold it for exactly five seconds. |
| 112.4 / 5,395,200 | Move closer and past the canonical meridian. |
| 216.2 / 10,377,600 | Strongest upper-image reveal, raised viewpoint and heating. |
| 235.1 / 11,284,800 | Fall toward 4.2° and cross the meridian, shifting foreground overlap. |
| 315.3 / 15,134,400 | Ascend from the opposite side; deliberately different parallax. |
| 400.2 / 19,209,600 | Final approach to the bright crest. |
| 426.7 / 20,481,600 | Ease outward as the score decays. |
| 452.127354… / 21,702,113 | Exclusive natural end. Last drawable tick 21,702,112. No loop, padding or mute tail. |

The landmark times are measured NW-25 RMS-bin accents, not claims about barlines or instrument identity. Smooth camera tracks interpolate those points; dose/intensity changes are continuous, not single-frame flashes. The entire composition lowers together: there are no independently shipped per-marker scenes.
