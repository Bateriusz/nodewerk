# Galloping Horse — After the Rain

The bay leaves the ridge at sunrise, accelerates across open country, runs through two passages of rain and comes to rest in the opening composition. The 16 shots share the 11,717,632-sample NW-24 clock at 48 kHz. The [master](galloping-horse.nwgraph) links five editable Full HD scenes. [Storyboard](storyboard.json) gives every global cut in samples.

The camera follows the horse with authored position and target paths for every shot. Each leg has separate transforms for four segments and a hoof. World travel is measured relative to the moving plain. The centre of the hoof wall sits 68 mm above ground in stance.

## Authored visual system

Each child is an ordinary standalone film graph compiled by the stock
`nw.shader.film` path; no sample-specific renderer code exists. The editable
geometry library uses the bounded solid operators of the engine:

* The horse combines a fifteen-station barrel, arched crest, twelve-station
  face, leaf ear, coronet-tapered hoof wall and S-curved switch with smooth
  unions for limb segments, bent-strand mane, forelock and tail locks, a
  layered far-side mane, chest, withers, croup, shoulder and thigh masses,
  blaze, chin, nostril rims, inner ear cups, coronet bands, heel bulbs and
  near-leg socks.
* The western valley adds saguaro cacti, a timber windmill with a spinning
  wheel, a red barn with silo and hay bales, a buckboard wagon, a telegraph
  pole row, rolling tumbleweeds, and the buttes, bluffs, boulders, sage,
  cottonwoods, split-rail fence and stubble fields, all from smooth unions and
  finite box repetitions. A drift root moves ground-attached scenery at the
  chapter gait speed and resets at the authored cuts; both butterflies keep
  their flight tracks.
* Distant ridges, cloud banks, the sun or moon disc and the night star lattice
  stay world-fixed. Each act uses its own material palette, four point lights
  (in the rain acts one light is a flash-gated bolt and the night act adds a
  warm fire glow), Reinhard tone mapping, bloom and bounded media haze.
* Every shot carries authored camera position and target paths; three entries
  use smoothstep camera transitions for a sweeping crane move into the first
  gallop, a storm close-in and the closing night reveal.

The two rain acts keep the water ground, one reflection bounce and falling
drop tracks. All values remain editable in Studio; the graph carries no
generated build artifact.

## Open in Studio

From the checkout, stage the source into a new directory. This copies the release [score manifest and control blocks](../../productions/nw24/score) alongside the master and all children. An Actions release ZIP includes that same closure in its editable folder.

```powershell
python samples/galloping-horse/sample.py stage build/horse-edit
python tools/nodewerk_studio.py gui --graph build/horse-edit/galloping-horse.nwgraph
python samples/galloping-horse/sample.py inspect build/horse-edit
```

Open a child graph and edit the sections of barrel, crest or face. The picture node owns the materials, objects, shot tracks and lights. Run python samples/galloping-horse/verify_edit.py to exercise a linked Studio edit in a temporary project.

## Compile or play

On Windows use the pinned [release toolchain](../../docs/ci/preflight.md) and a checkout with the [ordinary, generic whole-film exporter](../../docs/whole-film-export.md). From a checkout:

```powershell
.\samples\galloping-horse\build.ps1 -Output .\build\horse-release -Dxc (Get-Command dxc.exe).Source
& .\build\horse-release\galloping-horse.exe
```

### Optional ray-tracing comparison

On a Windows SDK checkout that includes the [generic inline-DXR exporter](https://github.com/Bateriusz/nodewerk/pull/103), stage this same master and build a separate comparison EXE. The normal FHD distribution uses Common; it does not silently select DXR. The experiment must be rebuilt and verified for this revision. An archive of the previous smooth-torso film is a historical control, not a result for the reauthored film. Use `build.ps1 -CompareDxr` in a separate new output directory to build and verify both asset paths, or call the underlying compiler directly from a release developer shell:

```powershell
python tools/nodewerkc.py export build/horse-edit/galloping-horse.nwgraph build/horse-dxr.exe --dxc (Get-Command dxc.exe).Source --film-dxr-comparison
.\build\horse-dxr.exe --verify-dxr-assets
$ticks = '2304000,4404000,7005600,9120000,11145600,2304000'
.\build\horse-dxr.exe --film-hash common $ticks
.\build\horse-dxr.exe --film-hash dxr $ticks
```

These global ticks exercise all five linked windows across the four acts, returning to the first point. Compare complete-frame hashes at matching ticks first. If they match, run `--film-profile` on those ticks in Common/DXR/DXR/Common order; look at queue-time versus Present separately and confirm positive hardware ray dispatches on the DXR leg. The [generic hardware procedure](https://github.com/Bateriusz/nodewerk/blob/4a2b30fa765ad041b8d3fe9f52d6929187141703/docs/film-inline-dxr.md) explains the counters and full playback checks.
