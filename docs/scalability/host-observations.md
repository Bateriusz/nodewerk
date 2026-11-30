# Reproducible host observations (not display timing)

One Linux host, while other tests were active. Same ordinary fields, camera,
material, ray quality and three native-coordinate controls. Only distant
instances were added. Build/run `python tools/film_growth.py --out <new-dir>
--dxc <actual-DXC>`; the program also does ordinary release export on Windows.
The Linux DXC binary identifies itself as `libdxcompiler.so: 1.8(dev;4662-416fab6b)`
from the 1.8.2407 distribution. Its version string is **not** the release Windows
DLL identity; no substitution of toolchain identity for shipping packages.

| Authored instances | Immutable scene B | Preflight ms | Actual CS6.0 DXIL B | Offline DXC ms | Conservative BVH visits / ray |
|---:|---:|---:|---:|---:|---:|
|70|14,652|7.4|44,656|560|83|
|256|52,596|31.4|44,656|391|95|
|1,024|209,268|271.2|44,656|736|193|

Common shader bytes stay constant at these sizes, not byte-identical (object-count
specialization). The three independent reference pixels stayed identical, including
two actual mirror hits to red and a nearer green object occluding dark blue.
The node and field budgets are strict conservative estimates, not executed counters.

Native offline audio: `c++ -O2 -std=c++20 -Isrc fixtures/audio/profile.cpp
src/audio/procedural_audio.cpp -o profile`, then `python tools/audio_growth.py
--out <dir> --profile ./profile`. Median of 17 runs, each 94×256 stereo frames
of identical one-voice work; later scheduled notes have no influence on this
interval. Every run returned signal checksum 61,552,760.

| Events | NWAS B | Decode + prepare ms | Render 24,064 frames ms |
|---:|---:|---:|---:|
|65|2,012|0.025|0.743|
|1,024|28,864|0.141|0.705|
|10,000|280,192|0.606|0.680|

The measurement supports load-time growth and callback isolation. No speedup
claim is based on the small differences. Independent coverage checks every
10,000 audible attacks, late seeks and dense polyphonic chunks.

### Two four-second capacity studies

`python tools/film_fragments.py <scratch-output-dir>` reproduces the tracked
test-source inputs beneath `fixtures/film-scale/` and generates editable test
graphs in the scratch directory. It starts from original NW-15 character and
spaceship geometry without altering either original film. `scale.latchkey` adds double rows of stitching
and fluted brass panels; `scale.umbra` adds independently placed ore bodies and
radiator indicators. There are 87/113 instances, ten lights, 562 independently
cue-bound particles, 134 scheduled notes (four buses), time-shaped 81-key
automation and sample-locked Foley per study. These are short examples, not full
artistic upgrades. In the bundled original native C++ offline writer each produces
192,000 frames, 768,044 bytes stereo RIFF, SHA-256
`8fa16ff37d6b3d1634ea8d0bf2277fc05b419a32b551a2230864beff8c5ecf8c` and
`bc56b3fd1f96f9121a63367234eff6c5531dae70670f77b9ac39c44eb50351da`.
The two studies are local fixtures for source, audio-bearing export and native
offline synthesis tests. This checkpoint does not provide hosted downloadable
study players or per-study hosted reference crops; that delivery remains open.
The independent 1440p headless readback uses its own control scene. Run the
physical protocol before making a claim about RTX 4060 Ti performance or audible
endpoint behavior.


### Native delivery of the two capacity studies

The product registry now declares `scale.latchkey` and `scale.umbra` as
derived-from-tracked-json native targets. Their geometry, scene, score and
manifest are exact tracked inputs. The ordinary editable graph is derived
in a scratch directory using the shared importer, and is delivered with
its digest and the source hashes; it is not falsely represented as a
tracked Git blob. The normal native build independently regenerates and
checks the graph and runs independent Common/Fallback and DXR builds with
native-coordinate CPU crops, without changing either original production.
The same shared native artifact verifier and physical handoff apply.
Both studies are native Full HD, not reduced-raster performance proxies.
Their delivery is pending successful hosted CI of this change; no
physical playback or capacity timing result is asserted by registration.
