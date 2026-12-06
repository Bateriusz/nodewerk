# NW-43: Theta editable source study

This draft authors the first 224 source beats (97.391 s) on a single 48 kHz
clock. Open `theta.nwgraph` in Nodewerk Studio, with the eight editable
Common scene graphs and JSON peers beside it. The soundtrack is an original
procedural timing-marker sequence, not a reconstruction of the music.

## Build the authored graph

From the repository root with the documented pinned Nodewerk toolchain:

```sh
python tools/nodewerkc.py validate samples/theta/theta.nwgraph
python tools/nodewerkc.py compile-package samples/theta/theta.nwgraph theta.nwp --dxc "$DXC"
```

With the normal Windows release build toolchain, the same source can be
submitted to the ordinary standalone export command:

```powershell
python tools/nodewerkc.py export samples/theta/theta.nwgraph theta.exe --dxc (Get-Command dxc.exe -ErrorAction Stop).Source
```

The published draft is not accepted for editable release-sample delivery:
the [current catalog](../../tools/ci/release_samples.py) does not enroll
`samples/theta/`. It therefore rejects this sample root rather than
qualifying an artifact. This draft intentionally does not alter CI, shared
catalogs or the repository's merge gates. Local compilation is not native
Windows/RTX, fidelity, performance or packaging qualification.

## Source and coverage

[Issue #112](https://github.com/Bateriusz/nodewerk/issues/112) and
[`timeline.json`](timeline.json) record the source graph identity and portions
authored, approximated and still absent. The camera, presentation and audio
share the source beat mapping; ordinary authored substitutes do not claim
reference pixel, engine-semantic or soundtrack fidelity. Neither source music
nor the photograph, original fonts, meshes, code, captures, compiled NWP or
executables are included. A wider rights/visual decision, the signed title
path, the distinct scene-material targets and later retained surface, and
remaining beats all stay open.
