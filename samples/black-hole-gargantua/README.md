# Black Hole Gargantua: The Bent Horizon

A new procedural orbital film for Nodewerk, inspired by the look of
Gargantua and Endurance in *Interstellar*. The score is the approved NW-25
source, unchanged. All new picture material is editable: the
[master](black-hole-gargantua.nwgraph) links three [Studio](../../docs/nw08-studio-authoring-editor.md)
children, one score and no prerecorded picture or audio.

| Picture chapter | Editable graph | Score clock range (48 kHz, end exclusive) |
| --- | --- | --- |
| The Bent Horizon | [horizon.nwgraph](horizon.nwgraph) | 0–10,444,800 |
| Orbital Rendezvous | [labyrinth.nwgraph](labyrinth.nwgraph) | 10,444,800–16,720,800 |
| The Last Image | [afterlight.nwgraph](afterlight.nwgraph) | 16,720,800–21,702,113 |

Picture and score conclude at the same tick, **7:32.127354**, with no added
silent tail. The fifteen new camera tracks alternate between a steep look
through the disk plane, a nearly edge-on silhouette, open wheel flybys,
axial and side inspections, and withdrawal. Chapter transitions cut the
camera, not the vehicle’s position or the continuous score.

The outer module wheel, sparse trusses and docking axis give the ship a
recognizable outline. The accretion disk is two genuine stock emitting and
absorbing annular volumes plus moving emissive solid strata. The lifted
primary image and dimmer secondary image are authored, camera-facing bands
for this visual design, not computed gravitationally lensed images of those
volumes. See the [creative brief](PROMPT.md) and [actual CPU frames and
evidence limits](evidence/README.md).

The second art pass adds independently seeded fine perturbations to
selected bright strata, a softer highlight falloff and more neutral
ivory rather than uniform sculpted bands. The dark shadow and sharp
equatorial plane remain separate. The wheel now uses real open rectangle
CSG portals, four-bay radial trusses and a bore through its lofted
docking spine. See [matched refinement frames](evidence/refinement.png)
for what the stock renderer actually shows.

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
