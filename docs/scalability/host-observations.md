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


### Ada capacity-study result and follow-up hero comparisons

The four-second capacity studies were delivered in green CI run
[46496050742](https://github.com/Bateriusz/nodewerk/actions/runs/46496050742),
tested merge `c712de2e376d09933a70299b5045492731491bc1`.
On the RTX 4060 Ti, 1920x1080 at 60 Hz, both completed the owner-operated
playback and 144 fixed-tick diagnostic frames, with all 60 CPU/GPU crops
passing the existing tolerances. The per-point warm GPU medians averaged
4.998/4.649 ms, respectively. These are diagnostic GPU frame spans, not
ETW-observed displayed FPS. The owner reported no substantial visible
improvement in hero detail. See the [physical observation](https://github.com/Bateriusz/nodewerk/pull/60#issuecomment-7290340461).
The original capacity studies remain useful for instance, emitter and score
scaling; their visual-detail criterion is not passed.

Two new eight-second studies, `detail.latchkey` and `detail.umbra`,
use exactly the same geometry operators, native exporter and player.
For the first four seconds the original local hero solids are shown
as a control; the second four seconds repeat the camera paths and
lighting relative to the newly modeled hero. Two separated scene cells
prevent cross-cell illumination and finite ray reach. The portrait
looks toward the actual front of the character (negative local Z);
the spacecraft has fore- and aft-quarter views. Both arms share the same
1920x1080 rendering settings, 2 samples, 96 march steps, one reflection
bounce and native shadows. No reduced raster or disabled detail is used
for the control. The prior 4-second procedural score repeats exactly,
with independent note IDs and the same automation; particles are omitted
in this geometry comparison rather than obscuring the hero (their
separate physical capacity proof is retained).

| Study | Control objects | Detailed objects | Control / detailed primitive definitions |
|---|---:|---:|---:|
| Latchkey | 5 | 96 | 17 / 240 |
| Umbra | 4 | 83 | 15 / 243 |

Counts exclude the shared portrait backdrop and count the authored leaf
definitions once per distinct object geometry root; they are descriptive,
not engine limits or measured GPU instructions. The actual details include
eye sockets, eyelids, lips, hair forms, cuffs, articulated finger shapes,
jacket panels and equipment, and layered ship armor, canopy framing,
radiator fins, recessed engine bells, fuel lines, service hatches and
landing struts. Native verification uses the ordinary registry and
independent build/crop path. A portable test checks real admitted graph,
source equivalence, matched cameras/lights, audio, and distinct visible
geometry via the CPU ray tracer. The same eight paired native fixed ticks
are included for subsequent physical measurement and visual inspection.

This is still a stylized procedural modeling experiment, not evidence of
photorealism. New skinning, shading/material models, texture workflows and
advanced animation remain potential NW-16 topics; the actual native
visual/quality result and GPU frame cost remain to be measured.


### Open native hero-detail diagnostics

See the [exact Ada observation](https://github.com/Bateriusz/nodewerk/pull/60#issuecomment-7292032222).
The Common hero Umbra discrepancy at tick 192000, pixel (1443,543), is
localized to the right radiator assembly. An independent double-precision
calculation reproduced the CPU RGB (0.33774095,0.28138513,0.24140666);
a simple FP32 arithmetic simulation retained the same hits and colors.
That simulation is not DXIL execution and does not establish a GPU root
cause. Both primary rays and reflected rays interact with the closely
spaced radiator base/heat sink. The first different operation on actual
GPU remains to be isolated. Do not relax the existing 0.02/0.01 gate.

The offline diagnostic tool `tools/film_pixel_probe.py` emits a separate
native stateless production player using the same prepared scene,
traversal, field, normal, direct light and reflection implementation. It
writes a strip of raw per-sample records (not a production image) at
native pixel coordinates. It retains the actual independent CPU trace,
source hashes, shader identity, index mappings and a diagnostic-only
hosted readback. For this investigation the PR-native CI step requests ticks 191999, 192000
and 192001, with a 3x3 neighborhood around (1443,543), when the diagnostic
tool or the corresponding authored fixture changes against the PR base.
Unrelated builds do not run this additional export. Run the diagnostic
player on Ada before drawing conclusions about the NVIDIA path.
Diagnostic source substitution is scoped to the offline tool; existing
production exports, thresholds, authored content and player ABI remain
unchanged.

If independently built standalones differ in capture bytes, the original
failure remains a hard failure. The evidence tool now records affected
pixel/word counts, bounds, maximum/RMSE and the largest differences,
then alternates the same two executables for up to 20 additional captures
within a 180-second diagnostic budget. CI uploads path-free diagnostics
even when the test fails. A later matching result cannot turn the
original mismatch into a pass. Full same-attempt CI is required; partial
retries cannot reuse a foreign release-template receipt.


### Ada full-frame cross-backend reproduction

The owner retained complete Common and DXR RGBA32F images for the
same exact revision and tick 192000 on RTX 4060 Ti, driver 610.88.
Archive SHA-256 `c9e13175aece3a58d7d79163fc4a58c131141adbf6f0399de3766aefb9ed315b`.
Both capture hashes exactly reproduce the previous fresh-process
runs. Of 2,073,600 pixels, 47 differ (141 float words); 26 have
a channel difference above 0.02. Max absolute difference is
0.2419530004; whole-frame RGBA RMSE is 0.00022272758. All alpha
values are one and all channels finite. Differences are clustered
around separate detail surfaces, including the antenna, wing
assemblies and landing gear. The original radiator pixel and its
9x9 neighborhood are identical across the two GPU arms. These
are two different correctness questions; neither the lower aggregate
RMSE nor a green hosted rerun resolves them.

One diagnostic strip now covers the radiator (1443,543) and three
cross-backend divergence centers (1192,307), (695,480), (669,484),
with exact native 3x3 neighborhoods and both samples at each tick.
The same offline tool compiles Common and optional DXR instruments
with the actual authored score; the hosted readback is Common only.
The optional player has compile-target provenance, not claimed hosted
DXR execution. Both instruments must be compared on the physical
GPU; the additional diagnostic branches can alter floating-point
code generation, so their recorded sample colors must also be
checked against the retained uninstrumented full-frame colors before
attributing any observed divergence. No production shading, quality
settings, or image tolerances are changed by these diagnostics.
