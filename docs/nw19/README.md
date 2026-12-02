# NW-19: fr-062: the cube

This is the original-source-informed, independently authored nodewerk
recreation of Farbrausch's **fr-062: the cube**. Its single playable sequence
has 15 shots, 504 beats and a 10,368,023-sample 48 kHz score (216.000479 s).
The ordinary standalone runtime synthesizes the score; it does not play an
Ogg/WAV, decode a captured video, or run the original player.

## Editable sources and export

- [`the-cube.nwgraph`](../../productions/nw19/the-cube.nwgraph) is the
  normal opening point for Studio or text authoring. Its editable scene
  and geometry are [`the-cube.scene.json`](../../productions/nw19/the-cube.scene.json)
  and [`the-cube.geometry.json`](../../productions/nw19/the-cube.geometry.json).
  Keep the canonical JSON and imported graph in agreement. The ordered
  [`the-cube.cues.json`](../../productions/nw19/the-cube.cues.json) binds all
  visual, music and title intervals to pinned reference IDs and exact ticks.
- [`the-cube.song.json`](../../productions/nw19/the-cube.song.json) is a
  normal post-NW-16 score. The source generators in `tools/nw19` are the
  convenient small editing representation for checked-in projections. A
  custom textual edit can instead be an independently imported graph/score.
- `python tools/nw19/author.py --check` rebuilds and checks all tracked
  projections. Edit `DESIGN`, light gates, transforms or `_titles()` in
  `tools/nw19/author.py`, source-bound Tilt controls in
  `tools/nw19/source_tilt.py`, and `PATCHES`, arrangement and gain curves in
  `tools/nw19/sopho_score.py`, then run `python tools/nw19/author.py` to
  reimport and edit/preview the resulting graph. Import regenerates the normal
  geometry graph and editable film parameters; there is no NW-19 runtime
  branch. Clip edges are authored absolute ticks on the exact decoded Q16
  beat clock, not a repeatedly rounded number of ticks per beat.
- A developer with the pinned Windows template and DXC can call ordinary
  `python tools/nodewerkc.py export productions/nw19/the-cube.nwgraph out/cube
  --player-template <release-player.exe> --dxc <dxc.exe> --audio-song
  productions/nw19/the-cube.song.json` (one command). That CLI example is
  **Common only**. Inline Ray requires the typed film specialization/bounds
  built and checked by the existing `nw13_physical_inspection.build` path;
  it is not an exporter profile-name flag. The standard product CI selects
  `nw19.the_cube` by its registered inputs, runs independent PE/package links
  and Full HD crops, and publishes equivalent Common and Fallback plus the
  separate DXR arm. To build those exact offline arms independently on Windows
  with the pinned template and DXC, invoke that same builder on a clean source
  commit (PowerShell example, fill the four arguments):

  ```powershell
  python -c "import sys; from pathlib import Path; sys.path.insert(0,'tools'); import nw13_physical_inspection as p; o,t,d,r=sys.argv[1:]; p.build(Path('.'),Path('productions/nw19/the-cube.production.json'),Path(o),Path(t),Path(d),r)" '<new-output-dir>' '<release-player.exe>' '<dxc.exe>' '<exact-commit>'
  ```

  Use the actual qualified CI artifact for validation, not locally built arms.

`python tools/nw19/evidence.py <new-directory>` produces RGBA32F crops of the
actual Full HD graph at every selected proof tick (declared shots plus
automatic cut/retime/light windows) and a clock/score record.
It is an algorithmic CPU control, not a native player readback or evidence of
RTX performance. `fixtures/audio/offline.cpp` uses the real shared C++ synthesis
for a full offline WAV without using a WASAPI endpoint. Reproduce the local
listening file (or use the standard build of the same offline fixture):

```sh
python -c 'from pathlib import Path; import sys; sys.path.insert(0,"tools"); import nw13_production as p; r=Path(".").resolve(); Path("/tmp/cube.nwas").write_bytes(p.playback_song(r,p.load_production(r,"productions/nw19/the-cube.production.json")))'
c++ -std=c++20 -O2 -Isrc fixtures/audio/offline.cpp src/audio/procedural_audio.cpp -o /tmp/cube-audio
/tmp/cube-audio /tmp/cube.nwas /tmp/cube.wav /tmp/cube-sample-plan.csv
```

A local full C++ render yielded 10,368,023 stereo frames, peak 0.77847 (about
−2.18 dBFS), no full-scale samples, and audible energy concentrated in the
main/return phases. This mix is intentionally mastered below the reference
Vorbis decode and the score/patches are independently interpreted. Neither
the [whole-duration numeric A/B](sopho-ab.v1.json) nor a sample-plan digest
is a listening sign-off. The reference clock and mix both show the main,
break, return and outro contrast; recognizable hook, phrasing, transients,
voice balance and visual synchronization must also be assessed by playback.
Shared
score rendering seeks/chunks on the same clock; positive edit controls
change PCM without changing that clock. No new oscillator, audio plugin or
dependence on the upstream recording was needed for this version.

## Architectural choices and actual comparison scope

See the [initial gap matrix and pinned reference evidence](initial-gap-matrix.md)
the [regenerable trace of all 395 reachable records](production-coverage.v1.json)
and [world-space surface mask contract](surface-material.md). The
[all-15 shot fidelity witnesses](fidelity.md) distinguish source
behavior from the independently authored scenes. The independently
modeled regular, bent, split and displaced carriers use existing SDF solids,
rotations, translations, repeated planes and seeded local displacement. Moving
surface coverage and the distinct edge tint share one action-tick material
with Common/DXR, rather than porting two legacy operator implementations.
Light windows follow the same presentation cuts; there are two active
lights per visual cue. The dark environment consists of a typed constant
sky term, adjustable ambient floor and ordinary lights, not a raster plate.

The 408–440-beat sweep uses ordinary carrier/light rotation tracks for
its visible roll, not a bespoke camera or a post-import rendered image.
The 64–96-beat Tilt shot uses the pinned reference camera, animated
regular sheets, three-center material field, radial fog, and a bounded
cyan bloom approximation. The original source SSAO is not implemented.
[Paired Tilt diagnostics](fidelity.md#second-implementation-slice-tilt)
separate in-shot geometry from optical and timing gaps.

`effects.title_layers` is ordered post-tone composition at exact raster
pixel centers. Each element declares a unique ID, original lowercase glyph
string, normalized `rect` (`left,top,right,bottom`), RGBA, absolute
`start_tick,end_tick` and separate fade durations. No external DIN font,
bitmaps or spatial text geometry is bundled. `effects.scene_fade` affects
only scene color in its declared window, not title coverage or depth. The
pre-tone vendor reconstruction path and reprojecting scene History cannot
preserve these display-space semantics, so a graph using them explicitly
rejects those combinations. No effect is silently stripped; the normal
Common/Fallback and optional opaque DXR path keep the complete image. Existing
NW-17 graphs without display effects retain their independent proof.

Creative differences: original materials, text style, note arrangement and
synthesis patches are replaced by editable nodewerk ones. The material and
lighting reproduce the basic thresholded color composition and motion, not
pixel-identical D3D9 task-specific shaders. Near/far perspective, lighting,
shadows and simple bloom carry depth; results should not be called a
reproduction of the original SSAO or defocus kernel. Geometric cave cell
variation uses bounded seeded displacement, not the original texture sampler.
See the [cue ledger](../../productions/nw19/the-cube.cues.json) for what to compare
at the opening title, groove entry, cave, build-up, return and final credits.
The decoded source, authors' description, opening reference still and
[108 time-addressed previews from the creator’s capture](kb-reference-preview.v1.json)
ground this work. The arc now follows the dominant warm/green/teal/pale
progression and recurring rounded cores and curved backgrounds, not a
series of similarly lit plates. A complete paired replay and the owner’s full
visual **and** listening decision remain independent checks.

## Windows delivery and acceptance

1. Select the exact passing PR run and immutable `film-native` ZIP with its
   verified delivery receipt. The Cube is under
   `native-targets/nw19.the_cube/` when another production is the primary
   target. Its production manifest inside `source/` includes the source
   credits and applicable license. Verify the commit/tree, archive and
   inner index SHA against the delivered receipt; do not use an older run.
2. Follow [physical native film validation](../performance/native-film.md)
   on the **RTX 4060 Ti** in a stable foreground Full HD session, using
   the separate bound Common and applicable DXR role. Original guard,
   exact source/embedded-score identity and complete collection are
   unchanged. The actual fraction beyond 216 s rounds up to 217 seconds;
   the collector receives 223 s and the player 245 s including original
   allowance. The shared validator rejects mismatched audio and captures
   outside its one-hour ordinary NWAS continuous-operation envelope.
3. In a separate nonmeasurement viewing pass, watch/listen to the entire
   reproduction, alongside official reference clips where available. Check
   matched shot/cue times, transforms, visual and musical transition
   alignment, cut/fade/title behavior, integrated audio health and real
   rendering (not generated frames). Collect exact scope and hash evidence;
   CPU/hosted results do not prove physical timing, complete audible
   playback, 60 FPS or artistic acceptance. Keep the PR open and unmerged
   pending the owner's decision.

## Attribution

Original production **fr-062: the cube**, Farbrausch, the ultimate meeting
2009. **chaos**, **paniq** (original score “sopho”), **fiver2**, **ryg**, and
**kb**. [Pinned reference/source and credits](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube).
The independently realized derivative artistic production, its procedural
art and score sources, and rendered A/V are provided under
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Changes include
rewritten scene geometry, newly composed controls and camera paths, original
procedural display glyphs, and an independently sequenced/synthesized score.
No code or binary media from Farbrausch is included. Reusable nodewerk engine
code remains under the repository's engine license.
