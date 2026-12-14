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
silent tail. Nine camera moves follow the shadow as the line of sight crosses
the disk. Six shots retain the orbital flyby paths with revised framing.
The original ship and orbit carry through the three chapters.

![Six timeline samples](evidence/light-in-orbit.png)

The six CPU previews above sample the master at ticks 2700000, 3900000,
5500000, 10300000, 15900000 and 21000000. Reproduce them with project.py
capture at 144 × 81. Older captures in the evidence directory document the
previous composition.

Two moving volumes model emission and absorption. The disk includes 24
differentially rotating strands and 36 orbiting highlights. The apparent
upper and lower arcs use displaced, clipped tori in a frame following the
camera. This geometric approximation does not solve Kerr geodesics.
The Common film path uses bloom and Reinhard tone mapping.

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
