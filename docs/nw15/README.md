# NW-15: Latchkey Protocol and Umbra Relay

Two original real-time films, each complete on its own. No recordings, lyrics, imported models, putative franchise vehicles or Farbrausch assets/code were used. All visible content is authored in nodewerk's editable schema; the same player synthesizes the soundtrack offline. The source licenses are the repository's. The NW-12A music/asset work is separate. **Hosted/physical/owner evidence is a separate qualification from source and portable tests.** Follow the per-film checklist below rather than treating a successful build as artistic or performance acceptance.

The current native targets use the [visual reauthoring](visual-reauthoring.md).
The original build and measurements described below are historical evidence;
do not infer the new films' performance from them.

## Download and launch

After **ci-verdict** succeeds, use the `current-production-<tested-merge-SHA>` artifact from the associated Windows production job. Keep the exact run, archive hash and receipt. Each title is separately launchable:

| Title | Artifact path | Running time | Authored sources |
|---|---|---:|---|
| Latchkey Protocol | `targets/nw15.latchkey/nodewerk-player.exe` | 74 s | [manifest](../../productions/nw15/latchkey.production.json), [scene](../../productions/nw15/latchkey.scene.json), [geometry](../../productions/nw15/latchkey.geometry.json), [graph](../../productions/nw15/latchkey.nwgraph), [song](../../productions/nw15/latchkey.song.json), [sample cue map](../../productions/nw15/latchkey.cues.json) |
| Umbra Relay | `targets/nw15.umbra/nodewerk-player.exe` | 76 s | [manifest](../../productions/nw15/umbra.production.json), [scene](../../productions/nw15/umbra.scene.json), [geometry](../../productions/nw15/umbra.geometry.json), [graph](../../productions/nw15/umbra.nwgraph), [song](../../productions/nw15/umbra.song.json), [sample cue map](../../productions/nw15/umbra.cues.json) |

Launch a chosen player on Windows x64 with D3D12, or use `nodewerk-player.exe --borderless` on a physical 1920×1080 desktop for an uninterrupted viewing. The film follows its audio sample clock and exits after the score; close its window to stop early. Exact executable, package and decoded score identity are in each role's `build.json`. Common/Fallback are independently compiled; the separate experimental DXR PE is under `arms/dxr`. Optional acceleration and its physical speed are not presumed. Native renders are authored with **1920×1080 internal resolution**; screenshots enlarged from a CPU preview are not native evidence.

## Shot and sound direction

| Presentation | Screen action | Sound |
|---|---|---|
| **A, 0–9 s** | Orbiting ferry, layered radiator rails, warm bridge line, near/far light field. | A sustained lower register with an offset bell cell and hull-pressure texture. |
| **A, 9–17 s** | Guest suite and visible furnishings establish the layout; a traveler resolves into a physical stance. | Vent texture, filtered rising body at 12.75 s, differentiated lock chime. |
| **A, 17–26 s** | Foot/hinge close view; forward contact, split shoulder/arm reaction, actual leaf swings into the corridor. | Sole onset, broad low wood transient at 21.15 s, decaying leaf stop. |
| **A, 26–37 s** | Energy pulses in a confined room. One agent falls; the slate agent breaches the threshold himself and runs. | Distinct arc burst versus floor transient; shoe cues follow the escaping agent rather than the fallen body. |
| **A, 37–47 s** | Slow authored action spacing; moving camera while world action freezes, reverses and resumes. | A sustained temporal wash and a lowered score; already emitted one-shot contact cues must not retrigger. |
| **A, 47–59 s** | Corridor depth and door continuity; the escaped agent draws a differently shaped fictional tool and incapacitates the traveler. | Draw latch, narrower local impact and higher halo separate the hand, strike and fall. The disruptor's actual presentation is delayed by altered transport. |
| **A, 59–66 / 66–74 s** | Aftermath and deliberate diegetic-free copper stencil counterpoint. | Open space, returning motif resolving over the home note, then ending chime and fade. |
| **B, 0–10 / 10–19 s** | The Silver Gannet freight runner enters a deep field; cut to the clearly different Black Kite pursuing. | Staggered response motif; differently panned and shaped thrust/turbine textures. |
| **B, 19–30 s** | Tight ore edge, banking and a failed interception. | First low accents accelerate into a sharper panned lance. |
| **B, 30–40 s** | Ore shelf hit; independently placed return lance and spall burst. | Thin release transient, then separate bright nickel and dark basalt contacts. |
| **B, 40–49 s** | The ore moon splits visibly into four rotating volumes. Expanding debris forces different evasive trajectories. | Low shock, upper debris wash, propulsion lift against a pivot in the harmonic bed. |
| **B, 49–59 / 59–69 s** | Paths diverge; the Gannet accelerates past the shadow field into the relay ring. | Retreating turbine, residual glint, resolution voiced in a new register. |
| **B, 69–76 s** | Relay-inspired stencil finale, final hold and exit. | Returned signal and tapered instrumental cadence, not an abrupt stop. |

The scene and compiled score share one 48 kHz authoring clock. Music stays on *presentation* time while A's World actions can reverse; already heard one-shot Foley is not played a second time. The cue maps identify every note/event's source and output sample and which shot contains it. Named native evidence ticks hold the actual visible muzzle, impact, disruptor and fracture states within eight samples of their cue; the scheduled cuts and action transitions still fit the inherited fixed-tick cap. These stills inspect content, not calibrated latency. On marked cuts, validate cue positions from the decoded embedded score, not a video editor's estimated frame alignment.

## Author and verify

Main now includes NW-14A at `0bffb733c55ffe6e45ae81156e34a45555976765`. The implementation started on the qualified CI parent `bcd07f8ded8b735a3d08b26cf1bca73670def2c8` (same tree), with the original merged NW-14 renderer at `f737765aabffae7c6939c351d08933295bf70ef4`. No new renderer, engine operator, audio processor or runtime is added. Spheres, boxes, swept capsules, torus/cylinder profiles, deterministic displacement, Boolean/smooth joins, repeat, material response, parented rotation/translation/scale, point lighting and shadowing, bounded particles and the native HDR-to-display operator are reachable. Accent lights share the engine's single scheduled flash route; individual in-world glow/impact shapes and emitter origin tracks stage other beats. Realism iteration changes the data, not the shader source.

Measured R2/R3 source dimensions: A has 32 objects, 118 animated keys and 61 linked NWAS events; B has 32 objects, 124 animated keys and 62 events. Their static 1080p workload estimates are about 222 and 218 billion weighted units respectively under the unchanged 225 billion admission limit. These are admission counts, not observed performance.

The procedural construction sources are `tools/nw15/{model,latchkey,umbra,scores,author}.py`. They are editable authoring aids, not a runtime. The checked-in versioned scenes/graphs/songs are the normal compiler/Studio sources; don't substitute a hand-made replacement package. The available renderer envelope drove the limit to 32 objects per film. Use the reproducible commands:

```sh
python tools/nw15/author.py latchkey umbra
python tools/nw15/author.py --check latchkey umbra
python -m pytest -q tests/test_nw15_productions.py
# Intentional diagnostic at a smaller raster; not native evidence:
python tools/nw15/evidence.py preview latchkey build/latchkey-reference --width 112
python tools/nw15/evidence.py preview umbra build/umbra-reference --width 112
# Use the same C++ PCM stream as PackagePlayer:
c++ -O2 -std=c++20 -I src tools/nw15/pcm.cpp src/audio/procedural_audio.cpp -o build/nw15-pcm
python tools/nw15/evidence.py audio latchkey build/latchkey-audio --pcm build/nw15-pcm
python tools/nw15/evidence.py audio umbra build/umbra-audio --pcm build/nw15-pcm
```

The audio command derives the exact NWAS bytes via the production linker, writes the complete stereo WAV and isolated music/effect diagnostics (same encoded notes, with the other bus muted), and reports PCM peaks, sample count, bus identity, digital clip count and FFmpeg-integrated loudness/loudness range/true peak estimates. When using a qualified native role, add `--role <extracted role>` to verify the exact package scores against the same linked NWAS digest. This is the production player's C++ **offline synthesis**, not a measurement of a real endpoint, driver, physical underruns, owner listening, or physical A/V latency.

## Exact native and physical review, separately for both titles

1. Verify the artifact via the case's trusted `ci-verdict` and exact archive receipt. Use an extracted `targets/nw15.*` directory for a **Windows** fixed-tick run such as `python tools/nw15/evidence.py native-stills umbra build/umbra-native --role <role-root>`. It checks the immutable package/PE/song, runs the actual native capture entry point, retains display-referred Full HD stills without applying a second tone curve, and hashes each raw frame. Run it for both titles. CPU reference images are useful to judge placement pending native measurements, never a substitute. For matched native studies (no effect on the qualified release), run `python tools/nw15/evidence.py native-compare latchkey build/latchkey-native-ab --role <extracted role> --template <pinned configured NW-07 release EXE> --dxc <pinned dxc.exe>`, then repeat for Umbra. The diagnostic variant is exported with the normal 1080p specialized compiler, uses the same exact score/camera clock, and is compared with the qualified Common player at six fixed samples. The receipt lists both graph/PE/package identities and paired PNG/raw-readback hashes. Match character/room/lighting and craft/ore/impact observations at those ticks; CPU images and a successfully reproduced route alone do not satisfy the native artistic requirement.
2. Request `film-native` artifact-only delivery, never a hosted physical runner. Use the proper per-role ZIP and receipt; paths for additional roles are under `native-targets/<production-id>/`. Follow [native film validation](../performance/native-film.md) on **physical RTX 4060 Ti**, with the exact inner ZIP/archive and inventory hashes, adapter LUID, sustained wide display mode and a stable foreground session. Run actual measurement with capture software and overlays off. Verify the approved NW-14 extent, present p95/actual frame progression and audio counters per title; take performance from the existing collector, not from the viewing video. The verifier bounds player and PresentMon windows to the actual embedded duration (maintaining the historical short-run minima), with a 180 s cap on this diagnostic tool. The existing performance criteria and raw still budget are not relaxed. No Blackwell run is required.
3. In a **separate** viewing-only pass, capture both uninterrupted runs as compressed video with recorded endpoint audio (e.g. OBS MKV with H.264/AV1, 1080p, 48 kHz). Keep the whole presentation, including A's freeze/reverse and B's pre/post destruction. Record its exact executable/NWAS hash, display/adapter, start frame, format, authorized sample-rate and frame-rate alongside the separate timing report. Do not stitch raw 1080p frames for a full 150 seconds: use the existing budgeted fixed-tick and clock checks plus a compressed continuous viewing clip. A consumer video is not calibrated A/V latency proof. Provide complete mix WAV and isolated listening examples for each score.
4. Owner reviews each runnable film and its native stills, continuity, modeling, score, effects, Foley, headroom and transport. Log technical pass, renderer differences, visual/artistic decision and audio decision independently. Don't relax mandatory details, the physical target or the native evidence requirement without recorded approval. See [NW-16 production gaps](production-gap-report.md).

The CI candidate may publish independently runnable exports before the late physical/manual activities. This is not a claim that both artistic outcomes, native look improvements or the physical frame-rate target are already validated.

[Measured offline mix levels and hashes](offline-audio.md) identify all six complete diagnostic renders. Use `evidence.py preview ... --draft-geometry` to compare a less refined geometry study at matched authored ticks; this comparison is labelled CPU-only until native captures exist. To record container/codec/hash metadata for a complete separate compressed viewing pass, run `evidence.py viewing-receipt <film> <new-output-dir> --role <verified-role> --recording <clip.mkv>`. It checks actual overlapping video and stereo-audio packet intervals for the full duration, with bounded support for OBS MKV lacking stream-duration headers. The receipt records format and coverage, not session authentication or calibration.
