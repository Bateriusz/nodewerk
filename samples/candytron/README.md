# Candytron: editable environment work in progress

NW-44 ([issue #113](https://github.com/Bateriusz/nodewerk/issues/113)) takes the
[original Farbrausch Candytron graph and source](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree)
as the structural reference. The authored half-open beat intervals and packed
render targets are documented in the [29-interval work map](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7465418543).
This editable draft is one stock Common composition with 14 scene sources,
20 of those intervals, and one independently generated marker score. It ends
at beat 216, tick 4,712,621 at 48 kHz (98.180 seconds). The complete demo is
not implemented. There is no final audiovisual acceptance claim.

## Open or compile

Open `samples/candytron/candytron.nwgraph` in Nodewerk Studio. Keep the
linked scene graphs and `neutral-clock.song.json` beside it. From the
repository root, in the documented toolchain, use the standard commands:

```powershell
python tools/nodewerkc.py validate samples/candytron/candytron.nwgraph
python tools/nodewerkc.py export samples/candytron/candytron.nwgraph out/candytron.exe --dxc (Get-Command dxc.exe -ErrorAction Stop).Source
```

The Windows command is the ordinary [whole-film build path](../../docs/whole-film-export.md).
Linux can export to NWP, not link or play the Windows executable. The
previous 19-cue checkpoint was exported to NWP with Studio and the ordinary
CLI, and verified with a reversible child edit. The 20-cue increment has only
source/structure and timing checks; compiler, Studio round-trip, CPU/native
render and physical RTX validation have not been performed for it.

The documented Windows helper uses only the ordinary compiler and stock
player checks; pass the SDK root and a build directory outside the editable
kit. From the repository root in the pinned Windows developer environment:

```powershell
.\samples\candytron\build.ps1 -SdkRoot . -OutputDirectory .\out\candytron
```

The generated `candytron.exe` and its export receipt are not checked into
source. The offline asset/transport checks do not prove physical playback.

## CI enrollment

`delivery.json` opts into the shared
[version 2 sample-local score contract](../../docs/ci/editable-release-samples.md)
introduced by [PR #126](https://github.com/Bateriusz/nodewerk/pull/126).
It declares the exact fourteen linked scene peers, this README, the build
helper and the local marker score. The declared NWAS digest matches the
master score node; the score and connected visual endpoint are both
4,712,621 ticks. When editing the score, regenerate its compiled NWAS
digest and keep both declarations and the connected endpoint in sync.
The standard existing lane independently verifies source, score, package
and ZIP; no sample helper is executed by CI. Enrollment is not qualified
delivery, final music approval, visual acceptance or release promotion.
The migration leaves all prior graph and score blobs unchanged.

## Known gaps

- Only bounded environment geometry, camera/light roles and timing are
  authored. The six opening environment children now use the centered
  unit-extents rule from
  [GenThree Cube](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/genmesh.cpp#L4320-L4329):
  tessellation counts are not dimensions. The cage correction changes no
  scene transforms, tracks, lights, shots or material values. Subdivided
  surface topology remains a separate comparison.
- Beats 184–200 link the original route's moving enclosure and separate
  foreground transform with independent stock panel geometry and three
  light roles. Actor geometry, texture passes and post are not included.
- Beats 200–216 use the same source `fx8_scene` environment with an independent
  fixed viewport and independent enclosure/foreground tracks from
  [Splines 67–69](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L3826-L3838)
  and the [second render chain](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/genthree/data/candytron_final_064.csl#L2204-L2234).
  The existing neutral geometry and lights are reused; the tracks use linear
  interpolation between source knots (not a qualified legacy spline evaluator).
  The two Layer2D passes, Crashzoom, textures and character remain absent.
- Held-up-vector windows approximate continuous camera roll; marker
  geometry and finite point proxies are not the original geometry or
  directional lighting. Projected material sampling, actor and pose,
  Layer2D, original post effects and original music are not delivered.
- No original media, geometry file, texture, fonts, code, or recording is
  included. The marker score is authored for this test, not a reconstruction
  of the original song. The graph's authored end and the intro executable's
  source quit predicate are different boundaries.
- The draft is technically enrolled under the new contract, but exact-head
  CI qualification and independent archive verification must succeed before
  calling any Windows delivery qualified. No physical RTX or audiovisual
  acceptance result is claimed.
