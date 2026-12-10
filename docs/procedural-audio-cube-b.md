# Reconstruct a soundtrack with The Cube B method

This guide builds a full, editable procedural soundtrack from a locally
available reference mix. It uses the same fitter and native synthesizer as
the selected B soundtrack of *fr-062: the cube*. The result is a synth
program, not a copy of the input recording. See the [original experiment
and A/B](nw20/assignment-06.md) and the [production score contract](nw20/score.md).
For note-by-note music authoring instead, see [procedural audio](procedural-audio.md).

## Choose the right method

Use B to reproduce **how a mix sounds over time**, not to infer a piano roll,
recover stems, or clone a singer. Transcribing pitches and choosing similar
instruments can get the notes and meter right but substitute the attacks,
bends, stereo field and room sound. Compiling such notes to NWAS v4 does not
make them a B fit. In this procedure the fitter follows the actual mix
directly, on its full decoded timeline.

At 48 kHz, the stock fitter uses:

| Component | Analysis window | Control interval | Retained information |
| --- | ---: | ---: | --- |
| Tonal partials | 3,072 samples (64 ms) | 960 samples (20 ms) | Lane, frequency in millihertz, left/right gain, relative stereo phase |
| Residual noise | 768 samples (16 ms) | 240 samples (5 ms) | Left/right residual gains and signed channel correlation in seven bands |

The tonal matcher reserves separate low, mid and high quotas, up to 22 keys
per row in 48 available slots. Continuing tones preserve oscillator phase;
entering and departing tones use separate slots and fade across keyframes.
The residual path estimates power the tonal model did not explain, then the
native engine generates seeded, filtered stereo noise in the bands
65–200, 200–520, 520–1,350, 1,350–3,300, 3,300–6,200, 6,200–10,500 and
10,500–20,500 Hz. It does not retain source waveforms, absolute carrier
phase, stems, sampled percussion, or an inverse-transform spectrogram.
Phase, filter and noise state continue through callback and authoring-block
boundaries. The method is lossy even when the audition FLAC is lossless.

## 1. Prepare the checkout and the reference

- Use a Nodewerk checkout containing
  [the B fitter](../tools/nw20/sopho_trajectory.py) and
  [the production trajectory compiler](../tools/audio_trajectory.py).
  Record the exact Git revision. The procedure below was validated against
  the interfaces at `26605e66afb886cda68ce70b8f3fe97e1e7feca6`.
- Use Python 3.12 with NumPy 2.3.5, FFmpeg and ffprobe with the needed
  input decoder and FLAC encoder, CMake, and a C++20 compiler supported by
  Nodewerk. SciPy is not used by the fitter recipe below; separate analysis
  or audition tools may require it. Record the version of each tool actually
  run. Use the project-pinned toolchain for a shipping build.
- Obtain the exact reference with appropriate rights. Keep the recording,
  decoded PCM, and comparison excerpts outside the checkout and out of shared
  CI. Record the reference SHA-256 privately. A synth program can reproduce
  a protected composition; replacing a recording with oscillators does not
  grant distribution rights.
- Use stereo. The recipe decodes to 48 kHz, preserving the stereo channels.
  It does not automatically upmix mono, downmix surround, alter gain,
  time-stretch, remove musical silence, or extend the ending.
- Use the **decoded frame count**, not MP3 container duration or timer
  output. MP3 encoder delay/padding can make those differ. One stereo frame
  is one timeline tick. The last visual cut belongs at the exclusive tick
  count, not the last sample index. At this revision the trajectory format
  supports up to 600 seconds and a 16 MiB native payload, whichever limit is
  reached first. Do not silently crop to stay under a limit.

From the repository root, an example Linux setup is:

```sh
python3.12 -m venv /tmp/nodewerk-b-venv
. /tmp/nodewerk-b-venv/bin/activate
python -m pip install numpy==2.3.5
git rev-parse HEAD
python --version
python -c 'import numpy; print(numpy.__version__)'
ffmpeg -version
cmake -S . -B /tmp/nodewerk-b-native -DCMAKE_BUILD_TYPE=Release \
  -DNW_ENFORCE_PINNED_TOOLCHAIN=OFF -DNW_BUILD_AUDIO=ON
cmake --build /tmp/nodewerk-b-native --config Release \
  --target nw_audio_offline nw_audio_contract
/tmp/nodewerk-b-native/nw_audio_contract
```

The `OFF` flag is for local development reproducibility, not a release
toolchain recommendation. On Windows, use an equivalent private directory
and virtual environment, build with `--config Release`, and use the actual
`nw_audio_offline.exe` and `nw_audio_contract.exe` paths (usually in the
`Release` subdirectory of a multi-config build). The Python adapter below
uses no shell-specific calls.

## 2. Fit and compile the entire track

Save this adapter as `fit_cube_b.py` in a private working directory. It only
adapts reference decoding and asset staging. It calls the stock
`sopho_trajectory.analyse` and `audio_trajectory.compile_authored` without
changing the fitter, tone/noise grids, or native renderer. The specific
`author_sopho_production.py` helper is digest-locked to the approved *Cube*
soundtrack; do not bypass that guard or overwrite the original production.

```python
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=True, indent=2) + "\n",
                    encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--attribution", default="Procedural reconstruction")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--reference", type=Path)
    src.add_argument("--editable", type=Path)
    src.add_argument("--manifest", type=Path)
    parser.add_argument("--reference-sha256")
    args = parser.parse_args()
    repo = args.repo.resolve(strict=True)
    sys.path[:0] = [str(repo / "tools/nw20"), str(repo / "tools")]
    import audio_trajectory as a

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    receipt = {"nodewerk_head": subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()}
    if args.reference:
        import numpy as np
        import sopho_trajectory as fitter

        ref = args.reference.resolve(strict=True)
        before = sha(ref.read_bytes())
        if before != args.reference_sha256:
            raise ValueError("Reference SHA-256 mismatch (pin the exact input)")
        probe = subprocess.check_output([
            "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=channels", "-of", "json", str(ref)])
        if [s.get("channels") for s in json.loads(probe)["streams"]] != [2]:
            raise ValueError("Expected one selected stereo stream")
        pcm = subprocess.check_output([
            "ffmpeg", "-nostdin", "-v", "error", "-i", str(ref),
            "-map", "0:a:0", "-ar", str(a.RATE), "-c:a", "pcm_f32le",
            "-f", "f32le", "-"])
        if not pcm or len(pcm) % 8 or sha(ref.read_bytes()) != before:
            raise ValueError("Invalid decode or reference changed during fitting")
        frames = len(pcm) // 8
        if not 0 < frames <= a.MAX_FRAMES:
            raise ValueError("Decoded duration exceeds the trajectory clock")
        samples = np.frombuffer(pcm, dtype="<f4").reshape(frames, 2)
        if not np.isfinite(samples).all():
            raise ValueError("Non-finite reference samples")
        score = fitter.analyse(samples, frames)
        fitter.write_editable(out / "editable.json", score)
        receipt["private_reference_sha256"] = before
        receipt["private_decoded_f32le_sha256"] = sha(pcm)
    elif args.editable:
        score = json.loads(args.editable.read_bytes())

    if not args.manifest:
        bank = a.compile_bank(score)
        frames = score["frames"]
        path = out / "track.song.json"
        manifest = {
            "format": a.MANIFEST, "version": 1, "duration_ticks": frames,
            "tick_rate_hz": a.RATE, "bank_sha256": sha(bank),
            "bands": score["bands"],
            "blocks": [
                f"sopho-b-control-{i:02d}.json"
                for i in range((frames + a.CHUNK_TICKS - 1) // a.CHUNK_TICKS)
            ],
            "attribution": args.attribution,
        }
        for name, begin, nt, nn in a.chunk_plan(manifest):
            tone, noise = begin // a.TONE_HOP, begin // a.NOISE_HOP
            # One control row per line; compact enough for the native peer cap.
            t = ",\n".join(json.dumps(row, separators=(",", ":"))
                             for row in score["tone_keys"][tone:tone + nt])
            n = ",\n".join(json.dumps(row, separators=(",", ":"))
                             for row in score["noise_keys"][noise:noise + nn])
            block = (f'{{"format":"{a.CHUNK}","start_sample":{begin},\n'
                     f'"tone_keys":[\n{t}\n],"noise_keys":[\n{n}\n]}}\n').encode()
            if len(block) > a.MAX_BLOCK_BYTES:
                raise ValueError(f"{name} exceeds the stock peer limit")
            (out / name).write_bytes(block)
        write_json(path, manifest)
    else:
        path = args.manifest.resolve(strict=True)
        manifest = json.loads(path.read_bytes())

    def read_peer(name, limit):
        peer = (path.parent / name).resolve(strict=True)
        if peer.parent != path.parent or peer.stat().st_size > limit:
            raise ValueError(f"Invalid trajectory peer: {name}")
        return json.loads(peer.read_bytes())

    nwas = a.compile_authored(manifest, read_peer)
    if not args.manifest and nwas[a.HEADER.size:] != bank:
        raise ValueError("Production compilation changed the fitted bank")
    (out / "track.nwas").write_bytes(nwas)
    receipt.update(a.inspect_nwas(nwas))
    receipt["nwas_sha256"] = sha(nwas)
    write_json(out / "receipt.json", receipt)
    print(receipt["nwas_sha256"])


if __name__ == "__main__":
    main()
```

Example invocation (substitute your actual 64-character hash). The output
directory must not exist:

```sh
REPO="$PWD"
REF="/path/to/private-reference.mp3"
WORK="/tmp/nodewerk-b-first-fit"
sha256sum "$REF"
python /path/to/fit_cube_b.py --repo "$REPO" --reference "$REF" \
  --reference-sha256 "PASTE_THE_64_CHARACTER_HASH_HERE" --out "$WORK" \
  --attribution "Track title and applicable attribution"
```

Use PowerShell `Get-FileHash -Algorithm SHA256` in place of `sha256sum`;
substitute the actual hash for the example value. Stereo floats are consumed only
during the private fit. This adapter does not save that raw PCM. The receipt
contains private reference digests; do not publish it without reviewing and
removing private fields.

## 3. Edit, recompile without the reference, and render

- `editable.json` is the all-song controls. Tonal rows contain
  `[lane, frequency_millihertz, gain_l_q15, gain_r_q15, relative_phase_q16_turns]`.
  Noise rows contain seven `[gain_l_q15, gain_r_q15, correlation_q15]` entries.
  Preserve the 48 kHz sample clock and both key grids. Edit this file, not
  the generated binary. Use `--editable FILE --out NEW_DIR` to restage
  and calculate the new digest; keep a known-good version for comparison.
- `track.song.json` plus its peers are the buildable source for Studio.
  The historical `sopho-b-control-XX.json` names are required by the
  current schema, even for an unrelated track. They do not contain *The
  Cube* music in this recipe. Use a separate directory for each soundtrack;
  never mix peers from different scores.
- The chunks are 24 seconds of controls each (1,152,000 ticks), except for
  the last partial chunk with the endpoint guard rows. Keep canonical names
  and ordering; do not reset phase or insert silence at chunk boundaries.
  The manifest digest identifies the raw NWAB1 bank. The graph must bind the
  **full NWAS v4** SHA-256, which differs because of the versioned wrapper.
- Use the normal native offline renderer, not the original recording or
  an external synthesizer. The `--trajectory` mode is for the raw historical
  NWAB experiment only; the manifest recipe emits canonical NWAS v4.

```sh
REPLAY="/tmp/nodewerk-b-recompile"
python /path/to/fit_cube_b.py --repo "$REPO" --manifest "$WORK/track.song.json" \
  --out "$REPLAY"
cmp "$WORK/track.nwas" "$REPLAY/track.nwas"
OFFLINE="/tmp/nodewerk-b-native/nw_audio_offline"
"$OFFLINE" "$WORK/track.nwas" "$WORK/first.wav" "$WORK/first.csv"
"$OFFLINE" "$REPLAY/track.nwas" "$REPLAY/repeat.wav" "$REPLAY/repeat.csv"
cmp "$WORK/first.wav" "$REPLAY/repeat.wav"
cmp "$WORK/first.csv" "$REPLAY/repeat.csv"
ffmpeg -nostdin -n -v error -i "$WORK/first.wav" -map_metadata -1 \
  -c:a flac -compression_level 8 "$WORK/track.flac"
ffmpeg -nostdin -n -v error -i "$WORK/first.wav" -f s16le "$WORK/wav.pcm"
ffmpeg -nostdin -n -v error -i "$WORK/track.flac" -f s16le "$WORK/flac.pcm"
cmp "$WORK/wav.pcm" "$WORK/flac.pcm"
ffprobe -v error -show_entries stream=codec_name,channels,sample_rate,duration_ts,time_base \
  -of json "$WORK/track.flac"
```

The commands compare the entire decoded PCM, not container bytes between
different formats. Expect stereo/48 kHz PCM16 and `duration_ts` equal to the
score ticks when `time_base` is `1/48000`. Exact replay on one toolchain is
not a promise that FFT fits from different builds or float toolchains will
produce identical hashes. Capture the build, source and payload identities.
Delete or retain PCM only within the controlled private workspace.

Check the native output for samples at either 16-bit rail and measure peak,
true peak, dynamics, stereo and continuity. Compare the head, loudest/densest
sections, edges of any suspected gaps, visual cue attacks, and ending.
If a revision clips or introduces gaps, fix the candidate and rerun the gates;
do not hide the issue with a limiter or normalize the shipping file in the
audition step. Where needed, exercise reset, irregular callback partitions,
seeks and final short reads with the native audio test harness. A portable
render pass is not proof of Windows WASAPI playback, hardware timing, or
audible fidelity.

## 4. Compare at the same loudness

Generate your test cuts **after** rendering each arm from sample zero,
so recurring synth state is identical to full playback. Use the exact same
48 kHz start and exclusive end ticks for the local reference, new candidate,
and, optionally, a previous candidate. Do not publish a listening pack
containing reference excerpts. Example private lossless cut, from sample
480,000 inclusive to 1,152,000 exclusive:

```sh
ffmpeg -nostdin -n -v error -i "$REF" -map 0:a:0 \
  -af 'aresample=48000,atrim=start_sample=480000:end_sample=1152000,asetpts=PTS-STARTPTS' \
  -c:a pcm_f32le "$WORK/private-A.wav"
ffmpeg -nostdin -n -v error -i "$WORK/track.flac" \
  -af 'atrim=start_sample=480000:end_sample=1152000,asetpts=PTS-STARTPTS' \
  -c:a pcm_f32le "$WORK/private-B.wav"
ffmpeg -hide_banner -i "$WORK/private-A.wav" -af ebur128=peak=true -f null -
ffmpeg -hide_banner -i "$WORK/private-B.wav" -af ebur128=peak=true -f null -
```

Read integrated LUFS and true peak from both summaries. For each cut,
`gain_dB = target_LUFS - measured_LUFS`; choose a shared target quiet enough
that `true_peak_dBTP + gain_dB <= -3` for every arm. Use constant gain,
no compressor or time stretching. For example, for a computed −4.5 dB gain
use FFmpeg `-af volume=-4.5dB` on that cut, write a separate audition file,
and measure it again. A very short/silent excerpt can give no meaningful
integrated reading: choose a longer comparable excerpt. If using fades, use
identical boundaries and curves on every arm. Disable playback
normalization. Do not apply audition gains, fades or cuts to the production score.

Listen first for attack, pitch movement, dense timbre, stereo placement,
quiet passages and the final decay. Compare headphones and mono if mono is a
target. Metrics such as attack-envelope similarity, relative band energy,
pitch-class balance and side/mid ratio help identify differences; they do not
prove identical instruments, lyrics, pronunciation, or a convincing mix.
Record whether direct listening was possible and what remains different.
More upper-band noise can improve an attack metric while sounding too bright.

## 5. Bind the score to a composition in Studio

The trajectory manifest is a **film-composition score asset**, not an
ordinary instrument-sequence `--audio-song` input for arbitrary graphs.
Use the normal [whole-film composition](../productions/nw20/the_cube.nwgraph)
as a schema example, but author new scene clips. In the new composition
directory, put `track.song.json` and every listed peer beside the top-level
graph. The composition reads exact, safe same-directory peers. Add a score
node referencing the manifest and the SHA-256 printed for `track.nwas`:

```text
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param source "track.song.json"
  param sha256 "<full-NWAS-v4-SHA-256>"
```

Connect `score.out` to the composition node's `score` input (graph syntax:
`input score score.out`). Keep the composition clock at 48,000 Hz and the
sum of primary clip durations equal to `duration_ticks`. Do not add a silent
coda to make up a mismatch. Cuts must not restart audio; drive any picture
freeze/reverse separately from the forward soundtrack clock. If you change the
score and restage it, update the score node's **compiled** digest and any
separate production acceptance binding before exporting from Studio. Use
[the playback checks](nw20/playback.md) where applicable, distinguishing
package verification from real endpoint playback at natural completion.

## 6. What to retain and what to publish

- Retain the editable manifest and peers, adapter/fitter revision, sample
  clock and cue timeline, native payload digest, repeat/FLAC verification,
  and A/B procedure. Store measurements and approval separately.
- Keep source media, decoded reference audio, original-media A/B clips, and
  private provenance out of the repository, release and CI. Before sharing a
  derived score or rendered audition, confirm the applicable rights and
  attribution and that the project owner intends that audience.
- Use explicit filenames for audition artifacts (candidate FLAC, sanitized
  receipt and instructions). Verify source identity and file contents before
  publication; do not archive an entire workspace. Register/routinely verify
  authored assets with their intended owner if they become production
  inputs; follow the [CI design contract](ci/design-contract.md) rather
  than disabling registration checks or using a graphics build to audition audio.
