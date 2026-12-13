# In Walks Barbarella: The Night Register

A complete **3:47.904** original tabletop-pulp film. A turquoise transit signal moves from a night ferry into a brass-and-velvet hotel. In the confusion at the hotel door, the guest wearing an amber comet crest slips through the violet arch on his own. Outside, his counterlight reverses the encounter. The story is carried by character poses, costume colors and a connected set rather than captions explaining the action.

![Twelve frames rendered from the picture graph](evidence/storyboard.png)

[Motion extracts: the hinged door, the held/reversed beat, the escape and the reversal](evidence/motion.gif) · [Escape landmark: approach, exact score cue, and after crossing](evidence/exit-cue.png). The storyboard uses 240×135 CPU reference evaluations; the GIF uses 96×54 evaluations enlarged without interpolation. Each extract samples consecutive intervals of the actual timeline, with the presentation time printed on the margin. These are inspection proxies, not captures of native Windows performance. The shipped graph requests 1920×1080.

## Build, run and edit

Use the repository's Windows x64 release toolchain (MSVC, CMake/Ninja, Python and pinned **DXC 1.8.2407**). Work in a developer PowerShell with those tools on PATH. The sample uses the Common D3D12 FL12.0/SM6.0 path; it requires neither DXR nor DLSS. SDK prerequisites: the generic whole-film EXE exporter [NW-29](https://github.com/Bateriusz/nodewerk/issues/84) and Studio linked-clip resolver [NW-31](https://github.com/Bateriusz/nodewerk/issues/86). A checkout of the original authoring baseline alone does not have those capabilities. For a separately extracted sample set `NODEWERK_SDK_ROOT` to the SDK checkout.

From this directory:

~~~powershell
.\build.ps1 -Dxc (Get-Command dxc.exe).Source
& .\build\in-walks-barbarella.exe
~~~

The script prepares editable score peers and verifies continuity; its final step is the ordinary SDK command, without generating visuals or selecting bespoke runtime code:

~~~powershell
python ..\..\tools\nodewerkc.py export .\in-walks-barbarella.nwgraph .\build\in-walks-barbarella.exe --dxc (Get-Command dxc.exe).Source
~~~

The standalone EXE is the runtime delivery; no images, scores, Python or external network access are required alongside it. The source distribution is separate: the two graphs, letterpress data, NW-26 manifest and all ten control-block JSONs. In Git those blocks live exactly once, in [productions/nw26](../../productions/nw26/README.md). Run `.\build.ps1 -PrepareOnly` to place local, ignored copies next to the graph. The helper refuses differing existing files rather than overwriting edits. For an isolated editable workspace use `python project.py prepare path/to/empty-directory`.

Open **in-walks-barbarella.nwgraph** in Studio. Its single clip links **noctilux.nwgraph** by filename. Open that picture graph to edit the geometry library; on the film node, its `scene` field holds named materials, parented bodies, joint keys, cuts, camera tracks, point lights and cue declarations. For example, rotate `comet_comet_crest`, change the roughness of `bronze`, or inspect the `b_head` track. The `production` field holds the transport and picture settings. Save the child graph before previewing or re-exporting the parent. There is no second recipe or generator that overwrites edits. Title placement/timing is editable on the parent. Its three original lines use Nodewerk's built-in letterforms. The film node's direct geometry inputs are ordinary typed geometry nodes, not a prerendered atlas or imported mesh.

## Get the Windows build from CI

Open the successful *Editable release samples* job on the production PR commit
and download its Actions artifact. Extract `in-walks-barbarella-fhd.zip`.
The top-level EXE is independent; `editable/` is the complete offline project.
`receipt.json` binds the score endpoint, exact published source tree, executable
SHA-256 and hosted native validation. The separate Linux CI verdict verifies the
actual ZIP. `delivery.json` declares every project file used by that lane; the
lane does not run the sample's helper scripts to produce the EXE.

Hosted evidence is deliberately distinct from live playback. On the RTX system,
run the top-level `in-walks-barbarella.exe` without arguments and check the whole
film, including the final credit and audio tail. `--verify-assets` and
`--verify-transport` check embedded assets/offline transport without requiring
a monitor or audio device; those checks are not FPS or WASAPI measurements.

## Cut and clock map

| Score seconds | Picture |
|---:|---|
| 0–8.320 | Exterior, boarding close-up, departing transit rings. Opening score pickup at 0.151. |
| 8.320–26 | Arrival, approach, articulated kick and swinging door at 21.800. |
| 26–54.140 | Connected lounge revealed; introduce the amber crest before the confrontation. |
| 54.140–97.240 | First light, reply at 73.010, crossing signals in depth; two guards fall without graphic detail. |
| 97.240–118.860 | Lead light decelerates. At 101 s all world transforms and the fixed lens hold; at 104 s rewind until 108 s; forward motion resumes from the revisited pose. |
| 118.860–153 | Action recovers, the heroine looks away, the center of the amber crest reaches the plane of the first violet arch at sample 6,739,680 (140.410 s). Follow the same costume into the corridor. |
| 153–183.580 | The survivor draws his docked prism after leaving the room, counters at 162.000; the heroine falls and remains breathing. |
| 183.580–227.904 | Quiet room, last guest, original credit at 215.890 over the closing phrase; 224.390 ringing decay. No coda or added silence. |

The escape synchronization check resolves the actual `comet_comet_crest`
world transform against the static position of `violet_arch_back_0`,
not just the declared cue label. At 48 kHz, the test brackets the crossing
within one nominal 60 Hz frame (800 samples) of the unchanged music cue.
The current authored scene crosses at exactly sample 6,739,680 in the
deterministic evaluator; physical presentation cadence is separate.

There are 23 contiguous camera shots. Geometry is an editable CSG library of boxes, spheres, scaled discs and toroidal forms; separate limbs, pivoted doors and costume parts use parented object tracks. Emissive rings and flecks are keyed in the same action-time domain instead of integrating stateful particles backwards. Visual rewind can revisit a light path, but editorial events are one-shot and the synthesized score never runs backwards. No extra scene SFX cover the music.

## Audio identity and measurements

The accepted [NW-26 score](../../productions/nw26/README.md) compiles to **3,839,628 bytes of NWAS4**, SHA-256 `a2d0db4cbc306138b789a4e97fda983aee40ded82552bd124a97fab0d39b4c4a`. Its complete 10,939,392 stereo frames at 48,000 Hz establish the exclusive picture endpoint. The accepted native little-endian PCM16 SHA-256 is `34ef0d0120b7d4a61a60868195bcbc96646298fba19a9c5acd6320c6e0807f02`. Publication authorization covers these procedural controls. No reference recording, decoded score, audition FLAC, lyric, third-party artwork or music-video footage is included in the repository source.

`python project.py check in-walks-barbarella.nwgraph` checks the native score binding, timing, matched forward/reverse/resumed world transforms and fixed lens, deceleration, key body positions and door swing. `python project.py capture in-walks-barbarella.nwgraph evidence-out --width 240 1047360 6768000 7970000` renders representative reference frames (Pillow needed only for these optional images). The graph authoring baseline was main `9d7edfca466e71876625b5d4147e2e75a5b57c4b`. Neither low-resolution CPU frames nor a compiled DXIL package establish real-time frame pacing, startup latency or physical RTX parity. QHD/UHD quality and throughput have not been measured. See the pull request for exact build/review status and artifacts.

[Local authoring receipt](evidence/authoring.json): using the generic NW-29 exporter and NW-31 graph integration, Studio and CLI produced identical native packages on unchanged source, then identical but different packages after a saved edit; restoring the linked picture restored the original bytes. The native sound render matched the accepted full-length PCM. This is a staged, stylized silhouette film rather than photorealistic footage. To regenerate all images, run `python make_evidence.py in-walks-barbarella.nwgraph evidence-out`.

For a non-destructive repeat of the character, material, animation, cue, and framing edit, run `python verify_roundtrip.py --dxc path/to/dxc.exe`. It copies the complete source closure into a temporary directory, saves and reopens the linked picture, decodes the changed scene from the real compiled package, checks that the original audio did not change, and verifies byte-identical Studio/CLI exports before, after and upon restoring the source.
