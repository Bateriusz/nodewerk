# Black Hole Gargantua: Light in Orbit

A new procedural orbital film for Nodewerk, inspired by the look of
Gargantua and Endurance in *Interstellar*. The score is the approved NW-25
source, unchanged. All new picture material is editable: the
[master](black-hole-gargantua.nwgraph) links three [Studio](../../docs/nw08-studio-authoring-editor.md)
children, one score and no prerecorded picture or audio.

| Picture chapter | Editable graph | Score clock range (48 kHz, end exclusive) |
| --- | --- | --- |
| Light in Orbit | [horizon.nwgraph](horizon.nwgraph) | 0–10,444,800 |
| The Narrow Passage | [labyrinth.nwgraph](labyrinth.nwgraph) | 10,444,800–16,720,800 |
| Redshift | [afterlight.nwgraph](afterlight.nwgraph) | 16,720,800–21,702,113 |

Picture and score conclude at the same tick, **7:32.127354**, with no added
silent tail. Fifteen shots cut on the score ledger: wide landscapes around
the shadow, close orbital passes with the Endurance in the foreground and
macro inspections of the docking hub. The original ship and orbit carry
through the three chapters.

![Five reauthored preview frames](evidence/preview-sheet.png)

The contact sheet above collects five CPU previews rendered at 640 × 360:
ticks 540000, 3606800, 8106000, 14470800 and 20472656 (The Edge of Night,
The Bent Horizon, Inspection Pass, On the Night Side and The Last Image).
Reproduce them with `project.py capture --width 640 --height 360 --tick ...`.
Individual frames are stored as [preview-01.png](evidence/preview-01.png),
[preview-02.png](evidence/preview-02.png),
[preview-03.png](evidence/preview-03.png),
[preview-04.png](evidence/preview-04.png) and
[preview-05.png](evidence/preview-05.png). Older captures in the evidence
directory document previous compositions.

Two moving volumes model emission and absorption. The disk carries 24
differentially rotating displaced filament rings and 36 orbiting embers.
Around the shadow, layered photon-ring shells, clipped upper and lower arcs
and softer veils share a camera-facing frame; eight thin lensed-star arcs and
a dense ecliptic star band complete the sky. This geometric approximation
does not solve Kerr geodesics. The Common film path uses bloom and Reinhard
tone mapping.

The Endurance keeps its rigid twelve-fold pressure wheel and open docking
spine. Rounded pressure pods, twelve radial trusses, cabin window strips, hub
beacons and eight point lights provide editable silhouette and lighting
detail. The camera paths use eased dense tracks with a few deliberate dutch
tilts for close inspection passes.

## Open, inspect or build

From the repository root, with an empty staging directory:

```powershell
python samples/black-hole-gargantua/project.py prepare build/gargantua-edit
python tools/nodewerkc.py validate build/gargantua-edit/black-hole-gargantua.nwgraph
python samples/black-hole-gargantua/project.py check build/gargantua-edit/black-hole-gargantua.nwgraph
python tools/nodewerk_studio.py gui --graph build/gargantua-edit/black-hole-gargantua.nwgraph
```

Open a linked child to edit the geometry nodes or the film’s scene and
production controls. The point lights, camera directions, docking profile,
orbit tracks and emission are saved source, not a reconstruction from the
evidence images. Preserve the master’s score hash and total length.

On Windows, with the [pinned toolchain](../../docs/ci/preflight.md):

```powershell
.\samples\black-hole-gargantua\build.ps1 -Output .\build\gargantua-release -Dxc (Get-Command dxc.exe).Source
& .\build\gargantua-release\black-hole-gargantua.exe
```

This is the ordinary standalone Common D3D12 route. The bounded-medium
path is not qualified for optional DXR. The Linux native package compile
and reduced CPU samples are not a Windows EXE, RTX playback,
frame-pacing, sound-device or subjective acceptance claim.

[Previous rebased source and its original visual evidence](https://github.com/Bateriusz/nodewerk/tree/73376a0383dcd416437e2b63507271921c37fe0d/samples/black-hole-gargantua)
remain available independently of this revision.
