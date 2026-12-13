# Galloping Horse

At dawn, a deep-bay horse crosses a mixed-grass prairie backed by eroded sandstone. The camera drops to hoof height, accelerates with the gait and pulls out across the draw. Coyotes work the far bank, vultures quarter the air and dry brush rolls off the trail. The later movements pass through cottonwood shade and a squall before drawing back into moonlight.

**Full-clock reauthoring study:** all four acts have new editable body contour, environment, secondary wildlife, materials, lighting and camera tracks. The proven planted motion control, clock, and original procedural NW-24 audio remain unchanged. The entire edit is technically reproducible, but this is not final photoreal likeness or Windows/RTX acceptance. The original delivery and evidence stay pinned at [the comparison revision](https://github.com/Bateriusz/nodewerk/tree/0d9c0c10616e6987673c65b8fe811d234d894d1b/samples/galloping-horse).

This is one **4:04.117, 1920×1080** procedural film. The editable [master](galloping-horse.nwgraph) binds the accepted NW-24 score and five [Studio](../../tools/nodewerk_studio.py) child graphs. The children share a world-space gait across cuts; each owns its actual geometry, animation, lights and materials. The film does not switch player processes, depend on rendered clips, or play an external audio file.

[16 rendered shots](evidence/views.png) · [Five gaits in motion](evidence/five-gaits.gif) · [Three gait transitions](evidence/transitions.gif) · [Authoring brief and references](PROMPT.md) · [Verification](VERIFICATION.md)

| Film time | Editable act | Camera and environment |
|---|---|---|
| 0:00–1:13 | [Before the hoof](prairie.nwgraph) | Close shoulder and head, grass-level walk, front-quarter trot, a rising lead-change reveal and a sustained low-to-wide gallop past the Badlands shelf. Rolling brush, a coyote pair and banking vultures supply separate depth cues. |
| 1:13–2:11.72 | [Grass sea](prairie-grass-sea.nwgraph) | High-sun shale draw, diagonal drop and front-quarter chase. The lens passes grasses and bank wildlife at different depths before the rear-quarter reveal. |
| 2:11.72–3:38 | [Cloudburst](prairie-cloudburst.nwgraph) / [Through the cloudburst](prairie-cloudburst-final.nwgraph) | Low near-bank approach and wet-coat tracking in continuous procedural rain. Finite, phase-continuous tiles and reflected puddles supply distinct layers. |
| 3:38–4:04.117 | [Moon run](prairie-moon-run.nwgraph) | Copper fill and blue moonlight separate the final canter, trot and walk. Late face framing widens into a long moonlit retreat. |

The two Cloudburst children meet at the existing 3:04 cut. The second keeps the authored local clock, weather and light trajectories; it is not a second player. Each [shot](storyboard.json) has a named camera position and target track, and a distinct score interval. The public NW-24 score remains unchanged: **11,717,632 stereo frames at 48 kHz**. There is no requirement to download a model, reference MP3, texture or image sequence.

## Open in Studio

From the checkout, stage the source into a new directory. This copies the release [score manifest and control blocks](../../productions/nw24/score) alongside the master and all children. An Actions release ZIP includes that same closure in its editable folder.

```powershell
python samples/galloping-horse/sample.py stage build/horse-edit
python tools/nodewerk_studio.py gui --graph build/horse-edit/galloping-horse.nwgraph
python samples/galloping-horse/sample.py inspect build/horse-edit
```

Open the matching child graph to change a shot: e.g. edit a section of `badlands_rib_profile` or change the complete torso proportions with `ribcage_solid`, rotate the `head_poll` using its animation track, change the tail motion or move the camera. The `film` node owns the scene and settings; the connected field operators are geometric data. Save the child in place, reopen the parent and re-export it. The storyboard and contact ledger do not drive playback. Changing the motion or terrain calls for a refreshed contact check. The inspector compares the stock implicit hoof sole with the authored terrain and measures travel per stride on the 48 kHz score clock; it does not infer a gait from camera speed.

Each foreleg now has a separately animated upper arm, forearm and cannon below the moving shoulder. The forearm turns at the elbow; the lower cannon folds backward at the carpus after lift, uncurls before strike, and is nearly aligned with the forearm under load. The fetlock and hoof are distinct from the carpus. A matching three-quarter view exposes the two separate leg planes where they overlap in silhouette in a side view. Each joint can be adjusted in Studio without a runtime rig plug-in.

## Compile or play

On Windows use the pinned [release toolchain](../../docs/ci/preflight.md) and a checkout with the [ordinary, generic whole-film exporter](../../docs/whole-film-export.md). From a checkout:

```powershell
.\samples\galloping-horse\build.ps1 -Output .\build\horse-release -Dxc (Get-Command dxc.exe).Source
& .\build\horse-release\galloping-horse.exe
```

From an extracted editable source folder:

```powershell
$env:NODEWERK_ROOT = 'C:\SDK\Nodewerk'
.\build.ps1 -Output C:\Build\horse-release -Dxc (Get-Command dxc.exe).Source
```

The builder invokes stock `nodewerkc export`. An explicit `-RepoRoot` overrides the environment; otherwise it falls back to the checkout two levels above the script. Supply a **new output directory**. The resulting standalone EXE contains the music, programs and visual resources and needs no SDK or Internet at playback. In the [Windows release lane](../../docs/ci/editable-release-samples.md), a green, verified ZIP for the exact published head is distinct from a local native-package proof.

For a reproducible view for Common/DXR comparison, use **global tick 2,304,000** (48 s, first-act gallop). Compare the same camera, source and export. The rain/puddle shot is a separate workload, not evidence that inline DXR is universally faster.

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
