# Production scalability: checkpoint and measurement protocol

Baseline: main `b2ab899ccff1d08ac3d682a5a3883012d1ce3c55`, tree
`e62baba60a29ff23c3f086d569f991aa7bbfaf58`. Preserve both original NW-15
graphs and the linked [published playback artifact](https://github.com/Bateriusz/nodewerk/actions/runs/46316472898/artifacts/15332635689).
The owner accepted those films as a baseline. Their Present counts and endpoint logs
are neither unique displayed frame counts nor a matched benchmark of new code.

## Matched Ada protocol (declare before code changes)

Use the same RTX 4060 Ti, adapter LUID, driver, display mode/refresh, power settings,
foreground window and native 1920×1080 output in a single owner-operated session.
Use exact-source player packages and verify component hashes. No rebuilding, OBS,
overlays, forced cold start or Blackwell experiment. First run an untimed warm-up
on each arm. Interleave baseline/new/baseline for the accepted NW-14 reference;
repeat if thermal/pacing drift prevents an interpretable comparison. Keep
identical camera, timeline, seed, material, effects and actual source resolution.
Profile admitted new workloads separately; don't substitute cheap new settings
for the accepted baseline. Preserve start/end times and PresentMon coverage.

Report real CPU/GPU times, p50/p95 frame times, startup, working set/VRAM, audio
worker CPU, observed starvation/discontinuities/underruns, compile/export cost and
dropped or missing evidence fields. Report presented and actually displayed unique
frames separately. Report native vs reconstructed output and optional vs Common
separately. A missing counter is unavailable, not zero.

Use the bracketed baseline repeats to establish noise **per metric and workload**:
a new result inside the baseline range is indistinguishable at this sample size;
an adverse result outside it must be rerun, not automatically waived. Reproducible
adverse changes require explanation and a matched owner disposition if material.
If timer resolution or run-to-run instability dominates, mark inconclusive, increase
the sample and disclose the raw observations. No percentage waiver or blanket
60 FPS claim. Capture/subjective listening is a separate pass outside the timed run.

## Baseline register (living; open rows are not implemented)

| Subsystem | Baseline source and restriction | Architectural cause / treatment |
|---|---|---|
| Film preflight | `tools/nw13_film.py`, `WORK_PROFILES`, `_workload`, `admit_film`, `project_inspection_rasters`: production 225B, 1080p, 32 objects, eight lights, 128 keys, single effect | Fixed whole-scene multiplied cost; distinguish actual live dispatch/resources and measured runtime from old proof profiles. |
| Lowering | `tools/nw13_film.py` / `shaders/nw13/film.hlsl`, common/DXR candidate mask, per-group frame array and generated tracks | Group-local storage and uint32 masks cannot scale by simply admitting larger arrays. Preserve stable tie/occlusion. |
| Geometry | `tools/nw13_geometry.py:Budget,_prepare_node,prepare`, `schemas/nw13-geometry-graph.v1.json` | Expanded-node/repeat/depth, primitive, memory and eval estimates mix different resources. Distinguish shared DAG storage from repeated evaluation and retain finite traversal. |
| Timeline | `tools/nw13_scene.py:_parse_track,_check_hierarchy_cycles,world_matrix`, `schemas/nw13-scene.v1.json` | Parent DFS depth 64, track key cap 4096 and linear interpolation scan; finite explicit object graph can be checked iteratively. |
| Particles | `tools/nw13_particles.py`, `tools/nw13_film.py`, shader | Authoring count and native reconstruction are separately bounded; do not admit data the renderer cannot execute. |
| Audio | `tools/nw13_audio.py:compile_sequence,_validate_budget,_encode_v2`, `tools/audio_song.py:decode_v2`, `src/audio/procedural_audio.{h,cpp}` | Total events vs simultaneous voices, static tables and full-song scans. Keep immutable sorted records and sparse active scheduling. |
| Audio second pass | `src/package/nwp_format.cpp:ValidAudioPayloadV2`, `fixtures/audio/offline.cpp`, `tools/audio_presentation_cues.py` and compact/studio | Duplicate independent readers and proof-specific buffers: changing only the author or decoder cannot produce a playable export. |
| Proof limits | `tools/nw13_physical_inspection.py`, historical profiles | Capture size/time and historical artifact-specific proof are not admission for an authored production. |

### Audio disposition (implementation cross-check)

* Source/schema: `tools/nw13_audio.py:expanded_tracks,compile_sequence,_validate_budget`
  compile reusable, nonrecursive clips, check expanded storage before copying and admit
  simultaneous half-open intervals rather than a total-event quota.
* Format: `tools/audio_song.py:decode_song,decode_v2`, `src/audio/nwas_wire.h`,
  `src/audio/procedural_audio.cpp:DecodeSong,ValidateSong,PcmStream` and the independent
  `src/package/nwp_format.cpp` validate v3 fields against available bytes and mix
  from an indexed, actual-peak pool. V1/v2 retain their original wire limits.
* Shipping: `tools/nw05_export.py:_attach_audio_manifest,_audio_playback_source`
  bind the expanded score and its measured polyphony to its hash; compact packaging
  wraps the canonical NWP bytes rather than rewriting AUDI. `src/studio/nw_studio_preview_host.cpp`
  shares native decode, independent preview admission and the WASAPI worker.
* Regression: `tests/test_nw13_audio.py` includes real C++ NWP v2/v3 round trips,
  10,009 events, 80 instruments, 10 automated buses and all 10,000 audible onsets;
  `tests/nw13_audio_contract.cpp` checks chunk and seek PCM. Hotel Corridor's
  legacy native WAV SHA-256 remains `af9240e45dd482acccff553ca154c7b930c8cf5f5c3a847066a40ba631b9d258`.
  No Windows/physical endpoint timing can be inferred from portable tests.

Implementation disposition and reproducible controls: [limit register v1](limit-register-v1.md).
The above baseline register is a historical inventory of the start point, not a list of still-open code changes.


## Stage II: fixed-tick GPU diagnostics (not playback qualification)

The accepted regression reference is the cached renderer at PR #60
`966fa2e8412cdcdb9925fdff0d81ab191bcc214c`. Keep its uninstrumented,
matched Ada measurements separate from stage profiles.

Production film players accept `--gpu-stage-profile --tick T`, optionally
`--frames N` to repeat the identical tick N times. With this flag only,
the full native player allocates a D3D12 timestamp heap and readback resource
at initialization, sized from the validated frame plan. It waits on the
existing post-Present retirement fence before reading or reusing the queries.
The synchronous diagnostic does not drive the WASAPI clock and rejects
`--audio-evidence`, recursive History and indirect/graphics frame schedules.
Normal playback does not allocate or issue these queries and does not add
a GPU wait. Never use profiling runs to claim FPS, startup or audio acceptance.

Each `NW_GPU_STAGE_V1` line carries nine comma-separated values:

    frame_index,render_tick,kind,instruction_index,shader_id,stage_tick,begin_counter,end_counter,queue_frequency_hz

The frame span includes the recorded compute/copy schedule and resource
barriers, but not DXGI Present, CPU time or physical display time. Separate
spans identify sampled predecessor dispatch and copy, each ordinary dispatch
and package copy, and (windowed only) display conversion and back-buffer
copy. Shader IDs refer to the linked package; frame uses instruction
4294967295 and non-shader operations use shader 0. The sample tick is
the authoritative predecessor tick for sampled History and the requested
effective frame tick otherwise. Convert counter deltas to ms with the
queue frequency; discard the first repeat for warm-stage comparisons.
Timestamp instructions themselves can perturb execution. Barriers and
other unbracketed commands account for part of the residual between the
whole-frame interval and individual spans; do not treat that residual as
a distinct shader duration. Particle shading is still fused into the
sample shader and cannot yet be isolated by command-level queries.

Example (same native raster, no audio, no ETW):

    player.exe --borderless --gpu-stage-profile --tick 120000 --frames 12

The independent 1440p headless CI readback additionally checks the real
timestamp sequence against its emitted compute frame plan and retains
the existing pixel oracle. WARP timing is not physical performance evidence.
Future Frame Preparation, refit and particle dispatches should appear as
ordinary shader-ID/instruction-index spans without profiler-specific
content logic. No new package opcode or format is required for profiling.


### Stage III comparison

Use the same twelve fixed-tick points as stage II: Hotel Corridor 24000,72000,120000,168000,216000,264000; Latchkey 626400,1304648,2668328; Umbra 480000,1506248,2131208. Use 12 repeats per point, discard the first and compare the complete GPU span and sample/feedback spans at the same native raster and quality. FilmPrepare is shader 3 for sampled History and shader 2 for stateless production; count its time in the total, not just the savings in FilmSample. Repeat the uninstrumented matched baseline/candidate/baseline qualification separately. Native CI/WARP capture parity establishes functional correctness only, never Ada timing.


### Stage IV comparison

Treat stage III (`e4e8fbe8f12e3efb61d06fd1c89ac8bb9a46342f`, tested merge revision `ac153573cfd799d06ea6157ed3970faaada994d3`) as the refit comparison. Repeat the same 12 fixed-tick points/12 frames on Ada. FilmRefit is shader 4 for sampled History and shader 3 for stateless production. Compare full frame spans, FilmPrepare + FilmRefit cost, current and predecessor sample spans, and the same output controls. The hardware DXR broad phase still has swept bounds; the refit optimization must not be reported as a hardware acceleration-structure update. Keep uninstrumented playback qualification separate.


### Stage V comparison

Compare to the accepted stage IV HEAD `75adfba1095dcf17c95487982324989891ba427c` (tested merge `57ad83fe3474bd93c749c2b5ac8cdc983b0f9e12`). Repeat the same twelve ticks and twelve repeats per point, including the first-repeat warmup exclusion. FilmParticles is shader 5 in sampled History and shader 4 in stateless production, only when the scene has particles. Charge its entire span and the added barrier in the full GPU frame, not only the reduction of FilmSample / History Sample. Record particle working-set bytes and exact image readbacks separately from the profiling runs. Keep uninstrumented PresentMon/audio qualification separate. WARP results are correctness evidence, not Ada timing.

## Historical matched baseline bracket and review disposition

The earlier owner-operated Hotel Corridor matched bracket recorded baseline /
first scaled candidate / baseline render-progress counts of 362 / 249 / 360,
and approximate median GPU Busy of 13.06 / 16.50 / 12.98 ms. The two baseline
observations give an observed range of 12.98–13.06 ms for that metric and
360–362 for the render-progress count, not a universal noise allowance or a
statistical confidence interval. The first candidate was materially worse
outside that bracket; the later optimization stages were motivated by that
regression. These rounded historical observations do not replace raw ETW
samples, matched measurements of the new review correction, physical DXR
readback or audio endpoint qualification. Reapply the same protocol to the
exact final artifact; mark missing measurements as unavailable.
