# Optional inline DXR for editable standalone films

The ordinary Windows graph compiler still builds a Common-only EXE by default.
To embed a comparison in the **same standalone player**, use a release developer
shell, the pinned DXC and the original editable graph:

```powershell
python tools/nodewerkc.py export fixtures/whole_film/rings.nwgraph out/rings.exe --film-dxr-comparison
.\out\rings.exe --verify-assets
.\out\rings.exe --verify-dxr-assets
```

All inputs live in the exported EXE; the report in
`out/rings.export/composition.json` identifies the package, score, sampled
routes, per-cue DXIL slot hashes, and executable. The last verifier checks
the actual compiled root and resource inventory. It doesn't render a frame.

**Download the hosted example.** The qualified GitHub Actions run publishes a
distinct `rings-inline-dxr-<tested-revision>-<run-attempt>` ZIP with `rings.exe`,
its compiler and verification receipts, checksum, usage notes, and two full
96×54 CPU previews of the authored Rings views (global ticks 2400 and 7200).
You can open the PPM images in a compatible image viewer. The Linux verdict
authenticates the exact artifact ID and run/attempt, then re-lowers the
pinned editable graph and peer blobs. It independently checks the Common
scene/commands and lowering fingerprint, exact DXR route/box/slot binding,
and reproduces the two CPU previews. The ordinary Signal ZIP is separate.

Windows checks that the actual PE rejects an altered optional resource while
Common still verifies and that the unrelated Signal package cannot accept these
ray slots. It runs one headless WARP fallback frame of a separate synthetic
scene. Neither the CPU previews nor the WARP fallback constitutes rendered
Common/DXR parity, presentation, or a hardware performance claim for Rings.

**Same-scene parity, timing and audio on RTX.** Select the test display's
native resolution (`--render-profile 1080p`, `1440p` or `2160p` when exporting).
Use AC power and a foreground window; do not resize, cover or switch displays.
Record adapter/device/driver, executable and package SHA, render extent and
selected backend. Example for the rings' two short cues at 48,000 ticks/s:

```powershell
.\out\rings.exe --film-hash common 0,2400,4799,4800,7200,9599,2400
.\out\rings.exe --film-hash dxr    0,2400,4799,4800,7200,9599,2400
foreach ($arm in 'common','dxr','dxr','common') {
    & .\out\rings.exe --film-profile $arm 2400,7200
    if ($LASTEXITCODE -ne 0) { throw "$arm exited $LASTEXITCODE" }
}
.\out\rings.exe --film-play common
.\out\rings.exe --film-play dxr
```

For each matching cue/tick/re-entry compare the complete RGBA8 SHA before
accepting speed numbers. Check `NW23_BACKEND` and the per-frame dispatch count:
zero for Common and positive for DXR. In each profile window discard the first
two warm-ups and compare repeated queue timestamp samples, separately from
application Present return intervals. Playback checks natural ending, cue
coverage, audio underruns and audio-clock discontinuities. No fixed FPS and
no presumption that DXR is faster. Qualify specific shots on 40xx and 50xx
with the same export and same ticks before changing a production default.

Without arguments this EXE runs Common. Explicit `--film-play dxr` rejects
unsupported adapters; only `--film-play auto` may retry Common, and only for
definite capability absence (SM6.5 / DXR Tier 1.1 / Device5). A PSO,
allocation or render failure is never reported as a successful fallback.
The embedded alternate payload is independently authenticated and replaces
only the scheduled main ray and, when present, DoF depth entries; Common
retains exact hit/material/compositing semantics. These are procedural AABB
queries, not a triangle renderer or a claim that every scene benefits.

This opt-in uses the existing bounded NWD2 format (filled scene cues, no
separate silent coda). Unsupported compositions fail explicitly during the
comparison build; they remain exportable ordinarily. A fixed cue name, song,
raster, source path or a reference film's fifteen-cue inventory isn't required.
