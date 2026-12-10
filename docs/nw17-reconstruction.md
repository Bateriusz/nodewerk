# NW‑17: optional D3D12 reconstruction

Native Common remains the default. It neither links the Streamline adapter nor ships NVIDIA libraries. Optional exports use the same editable production graphs and audio as Native; no authored operator, simulation tick, or audio cue selects the vendor mode.

| Export mode | Authored film dispatch | Output |
|---|---:|---:|
| `native` | 1920 × 1080 | 1920 × 1080 |
| `dlss-quality` | 1280 × 720 | 1920 × 1080 |
| `dlaa` | 1920 × 1080 | 1920 × 1080 |

These are the initial Full HD film profiles, not runtime adaptation. The optional player checks the selected adapter and the exact optimal input extent reported by the pinned SDK. It reports failure rather than substituting a spatial scaler. If runtime components are missing or the feature fails, run the separately exported Native artifact on the same content. Do not copy optional libraries into the Native artifact.

## Build and select a mode

Use the repository's pinned Windows build tools and the public NVIDIA [Streamline 2.14.16](https://github.com/NVIDIA-RTX/Streamline/tree/v2.14.16) headers (commit `625db07d4bca5abc67d781c42af7e7fb0761f1b6`). Nodewerk does not download the SDK. A compatible licensed NVIDIA runtime must be provisioned separately next to the optional executable under `streamline/`; the Nodewerk artifact does not distribute those binaries, development overrides, or models. The upstream production SDK may still invoke the driver updater even with optional updates disabled. Test the already-provisioned bundle against a network-disconnected validation host in NW‑19; offline SDK evaluation is not claimed before that test. Review the [upstream license and release](https://github.com/NVIDIA-RTX/Streamline/releases/tag/v2.14.16) before provisioning or redistributing any component.

Run `nodewerkc export` on `productions/nw15/latchkey.nwgraph` or `productions/nw15/umbra.nwgraph` using distinct output directories for each mode and `--audio-song` with that film's matching `.song.json`. For an optional executable specify `--reconstruction dlss-quality` or `--reconstruction dlaa`, the verified `--streamline-include-dir`, and the usual `--player-template` and pinned DXC. Leave both reconstruction flags off for Native. An NWP file or a generated player source alone is not an executable.

For Studio, build the root shader targets `nw17_dlss_inputs` and `nw17_dlss_output`, with root `NW_ENABLE_DLSS=ON` and `NW_STREAMLINE_INCLUDE_DIR`. Build the usual root Studio prerequisite targets. Then configure the separate Studio host with the same SDK options and the root build directory. Launch `nodewerk-studio gui` with the production graph, the optional preview host, and the same two reconstruction flags. An edited optional package restarts the preview process to avoid carrying SDK resources and history across graph changes.

## Hosted Common witness and the full-size physical gate

The Windows authoring job keeps the complete 1920 x 1080 Native, Quality and
DLAA deliveries. Before publication it binds all three actual standalone PEs'
embedded NWP and complete link manifest to the corresponding exterior
files and the exported file digests. The release reader checks the actual
Common/optional mode, internal raster and schedule, exact authored score and
presentation cues. Native has neither reconstruction parameters nor a guide;
the optional guide is player-owned and not an extra authored dispatch. The
job also keeps both real optional missing-runtime exit-24 controls. It does
not publish vendor libraries. After those controls,
the same newly built Studio host runs the separate 48 x 27 `production-v1`
Common witness at tick 800 without vendor libraries. Only the fixture's two
extent pairs differ from its pinned source; the packed scene and ordinary
Prepare/Refit/Particles/primary shader path are checked. The witness is not
part of the delivery.

This headless check requires a fresh 20,736-byte raw graph-present RGBA32F
image, exact loaded package and runtime schedule, one rendered frame, zero
Present calls, successful retirement and zero exit. It compares all RGB
samples to the independent CPU post-effect oracle (maximum 0.0625, RGB RMSE
0.0125); alpha must be exactly 1. A same-shaped foreign tick is a rejection
control. The fixture has no History or predecessor. A 30-second watchdog
bounds the complete fixture child lifetime; the native 5-second waits are
unchanged. This is hosted functional evidence, not a full-size image,
physical GPU, driver, playback, or timing result.

For the Latchkey visual replacement, require a separate exact-artifact Native
headless capture before integration unless the owner explicitly records a
task-specific deferral. Bind the tested source and independently verified
normal delivery, diagnostic host and Native NWP hashes, actual qualifying
RTX adapter, driver and Windows build. Run one fresh tick-800 frame of the
unchanged 1920 x 1080 package without software fallback. Require zero exit,
actual loader identity and extent, one retired frame, and the 33,177,600-byte
finite opaque RGBA32F buffer. Compare predetermined independent CPU crops
(sky, center and an edge) against the full-size capture; this is sampled
content evidence, not full parity. Headless readback does not establish a
visible Present, audio, vendor quality, playback or performance result. The
separate vendor and playback validation deferrals below are unchanged.

## Frame contract and later qualification

Film color reaches the SDK in linear HDR, with projective depth, unjittered current-to-previous UV motion, disocclusion/reactive weighting and sample jitter. Values not representable on the SDK-bound FP16 surfaces fail the frame with `reconstruction_input_hdr_out_of_range`, rather than silently clipping. The actual SDK output feeds tone mapping, normal presentation and readback. The vendor temporal predecessor is the last successfully submitted vendor frame, not the authored fixed History tick. For submitted ticks 800 and 1600, the respective predecessor at 1600 is 800 for SDK motion and 1200 for authored History. No successful submission means no temporal advance. Camera cuts, explicit Studio seeks, discontinuities and audio transport reset vendor history without changing authored state.

The CI reconstruction artifact includes the console diagnostic host and `diagnostics/nw17_capture.py`. For each mode use the same ordered timeline commands in one headless process, for example:

```text
python diagnostics/nw17_capture.py --host diagnostics/nodewerk-studio-preview.exe --package PATH-TO-MODE-PACKAGE --out matched-sr --profile-gpu-stages 800 1600 seek:2400 3200
```

Each frame includes an image digest and its stats file. The optional profile flag records actual D3D12 GPU timestamp intervals in separate `gpu_stage_rows`, including `reconstruction_sdk` when the selected renderer evaluates it. Ordinary Studio `runtime_pass_timings` are CPU record times, not GPU intervals. The host logs the Streamline and queried NGX feature version; retain the exact SHA-256 of the separately provisioned runtime/model binary and note if the SDK doesn't expose a finer loaded model identity. Render deterministic captures separately from the visible real-time playback benchmark, which must keep the original WASAPI transport.

Hardware evaluation is deferred to the unmerged NW‑19 candidate. Match artifact source and graph, adapter/driver/runtime, physical client resolution, output/dispatch extents and authored ticks across Native, SR and DLAA. Include motion, thin detail, cut/seek/reverse/resume, failure and fallback, and separately record GPU stage timing, present timing and memory. Synthetic shader and package tests establish format, wiring or math only; they do not prove physical output, SDK performance, or image quality.
