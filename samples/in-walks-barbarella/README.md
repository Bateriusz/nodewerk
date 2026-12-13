# The Night Register · In Walks Barbarella

**Current art pass:** [New atompunk opening and locale plates](RETROFUTURE.md)
show the rebuilt sets, lighting and newly cut camera plan across all ten chapters. Narrative timing and the original score are unchanged.
The older storyboard and extracts below document the prior direction, not the current camera cut.

A complete **3:47.904** original Art Deco space-opera film. The mothership is seen through its brass navigation instrument; a turquoise transit signal places Barbarella in a hotel. The crested guest slips through the violet arcade of his own accord. When she follows, his prism reverses the encounter. One continuous procedural score drives the picture; the music does not rewind when the image does.

![One source-rendered frame from each of the ten chapters](evidence/storyboard.png)

**See it move:** [bridge portrait](evidence/astrolabe.mp4) · [turning door](evidence/the_gilt_leaf.mp4) · [slowdown, hold, rewind and resume](evidence/still_life.mp4) (97.875–112 s) · [arcade and escape](evidence/the_violet_arcade.mp4) (138.5–146.25 s) · [reversal in the mirror corridor](evidence/after_the_threshold.mp4) (159.5–168.125 s). The five silent extracts contain individually evaluated 320×180 frames at 8 fps, without frame interpolation. Times are first and last rendered samples on the unbroken presentation clock. The [ten-chapter moving contact reel](evidence/motion.webp) and [escape at the score cue](evidence/exit-cue.png) include timestamps. In the [lit bridge close-up](evidence/portrait.png), the curved hair catches the warm key light, and the collar casts a shadow below the jaw. The hair, brows, cheeks, chin, eyelids and lapels are separately editable. These references show stylized sculpture, not photorealism or a recording of real-time hardware frame pacing.

[Inspect the 176 s handoff and matched 193 s wide aftermath](evidence/aftermath-continuity.png). The lenses cut deliberately; the corrected settled pose carries at the same action tick. The wide comparison is R6 versus R7 at the identical presentation time, rendered by the stock CPU evaluator.

[Compare the owner-played original and the new cut at the same three soundtrack ticks](evidence/before-after.png). Both columns are unscaled 240×135 reference frames. All six were independently rerendered with the stock CPU evaluator and match exactly.

## Build and play one standalone film

Use the Windows x64 release SDK (MSVC, CMake/Ninja, Python and pinned **DXC 1.8.2407**). For extracted editable sources, set `NODEWERK_SDK_ROOT` to a matching checkout. `build.ps1` copies the approved score sources beside the parent only if absent or identical. It does not generate scenes. In a developer PowerShell, from this directory:

```powershell
.\build.ps1 -Dxc (Get-Command dxc.exe).Source
& .\build\in-walks-barbarella.exe
```

This invokes the stock `nodewerkc.py export in-walks-barbarella.nwgraph <output>.exe`. No demo-specific executable, imported meshes, precomputed frames, source samples or network are needed for playback. The normal renderer is Common D3D12 FL12.0/SM6.0; DXR is not required. When offered by the [current source-bound product route](../../docs/ci-routing.md), extract the selected, independently verified `in-walks-barbarella-fhd.zip`. PR Build is not an artifact qualification; the generic candidate, integration and current-main production routes have different scopes. An editable ZIP's top-level EXE is independent; `editable/` holds the offline project and `receipt.json` binds the build, executable, source and score. Hosted verification is not a physical RTX performance test.

## Ten chapters, one continuous edit

Open `in-walks-barbarella.nwgraph` in Studio for the clip sequence, titles and master clock. Each linked `.nwgraph` is an ordinary independently editable picture graph, not an EXE or an isolated soundtrack. The two camera setups in each chapter give twenty shots overall. The bridge and hotel share character identities, color cues and articulation, but use distinct framing, set depth, lighting and action.

| Score time (s) | Linked scene | What to look for |
|---|---|---|
| 0–8.320 | `astrolabe` | Mothership instrument, then the bridge portrait: grazing key and cool rim across an articulated face and curved fitted costume. |
| 8.320–16 | `immersion` | The blue transit signal blooms between the ring instrument and the hotel arrival. |
| 16–26 | `the_gilt_leaf` | Side-on approach to an inlaid, pivoted door; its swing lands at 21.800. |
| 26–54.140 | `orchid_lounge` | Layered hotel interior. The amber comet identifies the guest before the encounter. |
| 54.140–97.240 | `mercury_exchange` | Fictional colored signals cross several depths in the lounge. The reply lands at 73.010. |
| 97.240–125 | `still_life` | Motion slows to a full hold at 101 s. The visual clock runs backward from 104–108 s and then forward; the music never stops. |
| 125–153 | `the_violet_arcade` | Cross-cut between heroine and independent escape. The crest crosses the first arch exactly at sample 6,739,680. |
| 153–176 | `after_the_threshold` | Outside the room, the guest reveals his prism. Reflections, costume and posture carry the reversal at 162 s. |
| 176–208 | `last_guest` | The room settles. The same guest and heroine are still identifiable in the aftermath. |
| 208–227.904 | `the_register` | Last folio and original letterpress titles over the closing phrase; no added coda. |

Edit shape stations on a `nw.geom.section_loft` node (e.g. `atelier_loose_wisp` on the bridge) or change its ordinary transform/material. The child film node owns its lighting, object hierarchy, timing and lenses. Save the child and preview or export the parent. There is no separate recipe that overwrites edits. As a basic control, change one bridge hair station and re-export; the picture package must change and the music must not. The [section operator](../../docs/section-loft.md) also documents its precision contract. The original owner-played version remains independently inspectable at [the R4 revision](https://github.com/Bateriusz/nodewerk/tree/7c21e1e39ef7931a162b7e3c388352b333ea7750/samples/in-walks-barbarella).

## Compare Common and inline DXR without changing the shipped default

On a supported RTX 40/50 system, build a **separate opt-in** dual-mode image and run both backends from that same image. The shot at 162.25 s includes characters, the mirror arcade and occluding set elements. Compare the pixel hash and active-path markers first; only then compare repeated timings. A forced DXR run is not allowed to pass as Common. `--film-dxr-comparison` does not mean that ray traversal is faster.

```powershell
.\build.ps1 -CompareDxr -Dxc (Get-Command dxc.exe).Source
$exe = '.\build\in-walks-barbarella-compare.exe'
& $exe --film-hash common 7788000
& $exe --film-hash dxr 7788000
foreach ($route in 'common','dxr','dxr','common') { & $exe --film-profile $route 7788000 }
```

The local paired shader compilation preserved the exact Common package and produced an alternate world-query route for this scene. The native Common/DXR comparison, GPU times and actual FPS for this revised artwork still require hardware; no speedup is claimed. Both images still play Common by default.

## Verify and reproduce

* `python project.py check in-walks-barbarella.nwgraph` checks clock, whole score, clip ordering, visible crest/arch crossing, frozen poses, reverse/resume, selected camera, identities and the reversal. First run `./build.ps1 -PrepareOnly` in PowerShell if using a Git checkout. Editable score blocks live once in [productions/nw26](../../productions/nw26/README.md).
* The corridor witness tests the exact convex outsole vertices against the unchanged solid runner at 8 Hz through the entire take, including both planted feet and the descent. The sample test also checks every neighboring cut for carried cast transforms, the adjacent floor supports, and a negative that reinstates the obsolete left-leg pose. See the [authoring receipt](evidence/authoring.json) for the signed clearances and original comparison.
* `python verify_roundtrip.py --dxc path/to/dxc.exe` makes a temporary source copy, edits a child in Studio, saves/reopens, exports with both Studio and CLI and compares the embedded native scene tables. Restoring that child must reproduce the original package. The [authoring receipt](evidence/authoring.json) identifies the measured local results and limits.
* `python make_evidence.py in-walks-barbarella.nwgraph evidence-out` renders the contact sheet, exit sequence, portrait and timed WebP with Pillow and the stock scalar reference evaluator (slow). Add `--clips` with `ffmpeg` on PATH for the five silent MP4 extracts. Each frame is taken from its actual sample time, with no interpolation. With the original owner-played editable source unpacked, add `--compare-r4 path/to/R4/in-walks-barbarella.nwgraph` to reproduce the matched three-frame comparison. Add `--compare-r6 path/to/R6/in-walks-barbarella.nwgraph` for the four-frame aftermath witness. The [motion receipt](evidence/motion.json) binds the checked-in clips to their exact source and sample times.
* The selected NWAS4 score is 3,839,628 bytes; its SHA-256 is `a2d0db4cbc306138b789a4e97fda983aee40ded82552bd124a97fab0d39b4c4a`. It is byte-identical to the owner-played original. The accepted full-length stereo PCM16 hash is `34ef0d0120b7d4a61a60868195bcbc96646298fba19a9c5acd6320c6e0807f02`. No reference recording, third-party footage, copied song lyrics or imported character assets are included.
