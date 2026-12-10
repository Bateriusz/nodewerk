# NW-21: one ordinary native 4K playback

This bundle contains the exact sealed ordinary 3840×2160 Cube executable.
It enables its existing low-overhead app Present-return log for one
continuous, audio-driven playback. No diagnostic shader substitutions, extra
GPU waits, fixed-tick retest, baseline repeat, screen capture or PresentMon.

Extract to a fresh directory, on the same RTX setup as the previous result.
The desktop must fit 3840×2160; 4096×2160 is fine. Run in Windows
PowerShell 5.1 from the extracted directory:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw21-probes.ps1
```

Keep the demo foreground until the natural ending (about four minutes).
Return only the printed `nw21-result-<id>.zip`, even if the script reports
an error. It contains the sealed build receipt, raw clock rows and status
logs, not image or audio recordings. It checks native viewport and backbuffer,
all 15 cues, the closing caption, the original B score, and audio continuity.

The comparison uses the previous accepted ordinary playback at `26e3b1e`,
not a repeated run. Compare nearest-rank p50/p95 using adjacent application
Present returns within the same cue only, requiring both endpoints inside a
selected window. In addition to the full `c_pre_c` and `c_pre_f` cues,
use matched windows around 2,400,906 / 2,304,005 and 4,090,983 / 4,278,867;
compare `c_break` and unchanged cues, including `c_post_ab` and
`c_post_aa`. Report sample counts, low-rate stretches and remaining
slowdowns. 16.67 ms is an advisory target, not a pass/fail limit; these
intervals describe the application, not displayed frames or scanout.
