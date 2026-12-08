# NW-156 experimental physical RTX diagnostic

Do not merge this diagnostic branch or treat its build as production qualification.
Use Windows PowerShell 5.1 and Python 3. Run from the extracted artifact:

```powershell
powershell.exe -NoProfile -File .\run.ps1
```

This runs one stock Common, two independently built stock DXR arms, bounded repeats, then a separately instrumented DXR executable, all at the exact Hotel Corridor qualification-v1 48x27 tick 148800 with normal History and bloom. No software adapter, physical Present, audio, driver changes, or network uploads. If the default is not NVIDIA, use -Adapter HIGH:LOW for an actual DXGI LUID. Retain the entire evidence directory and ZIP. Share the ZIP privately; stdout/stderr can contain local paths. First captures are never overwritten.

The all-group trace is deliberately larger than D2.1: two phases × 24 groups × 100 tile slots × 1,696 bytes, plus 1,296 × 128 feedback bytes, plus five 20,736-byte surfaces. Each slot contains owner/tick/action/lane, post-dust tile sample, actual owner bloom and sample output, shading, six role-tagged rays and each attempted wall. Full coverage avoids preselecting a reprojected pixel. The distinct UAV and readback use explicit transitions; no shipping package ABI changes. The five surfaces are predecessor resource 2, its copy in 3, current resource 2, its copy in 4, and final resource 5. The first four contain RGB/depth; only the last is opaque RGBA. AS records are actual input AABB words and prebuild sizes, not opaque driver memory. Trace capture is limited to one fresh native tick per process.

Report statuses are observations, not proof of cause. MATCHED_TRACE_DIVERGENCE_CAPTURED requires a complete clean trace byte-identical to good stock and an instrumented anomalous frame matching bad stock. No reproduction or no matched pair is inconclusive; instrumentation may change scheduling/compilation. The collector reports original A/B and Common comparisons even if the trace fails. Build-only CI does not execute this tool. No independent review or physical qualification has yet happened.

## Full native proof tick sweep

The bundle embeds the exact qualification tick set derived from the production fixed ticks, transport events and flash onsets using the same selection as the ordinary native frame-set measurement (maximum 32). The collector additionally captures fresh stock Common, DXR A and DXR B at each other tick, preserving all raw images and per-tick comparison records. At 148800 it reuses the original first captures, not later repeats. The detailed trace remains specialized to 148800. The sweep checks exact A/B bytes and unchanged Common-to-DXR max 0.02/RMS 0.01 thresholds. `qualification_sweep` and `incident_status` distinguish observations; incomplete capture is not a pass. A clean sweep is not production qualification or a historical RCA. Other-tick trace instrumentation and CPU/edited-scene controls are not included.
