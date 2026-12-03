"""Transcribe the pinned Sopho mix into editable Nodewerk oscillators and percussion.

Authoring only. The native exporter and player consume the resulting instrument
sequences without a decoder, Python, the recording, or the reference checkout.
"""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import find_peaks

ROOT = Path(__file__).resolve().parents[2]
MASTER = ROOT / "references/farbrausch/fr_public/altona_wz4/demos/the_cube/sopho (edited).ogg"
SHA256 = "cb4e8d108d9c4722140bb9edf5efe7c5d3c6936798c114feb463e348d2aba8d7"
RATE = 48000
HOP = 1920
WINDOW = np.hanning(4096)
PANS = (-0.75, 0.0, 0.75)


def decode(master=None):
    master = Path(master) if master is not None else MASTER
    if hashlib.sha256(master.read_bytes()).hexdigest() != SHA256:
        raise ValueError("unexpected reference recording")
    pcm = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(master), "-ac", "2",
        "-ar", str(RATE), "-f", "f32le", "-",
    ])
    return np.frombuffer(pcm, dtype="<f4").reshape(-1, 2)


def instrument(name, pan, noise=False):
    return dict(id=name, waveform="noise" if noise else "sine", seed=29,
                gain=0.65, pan=pan, envelope=dict(attack_ticks=96, decay_ticks=0,
                sustain=1, release_ticks=192),
                filter=dict(type="one_pole_lowpass", cutoff_hz=16000))


def voices(frame):
    # Fit prominent partials separately below/above 250 Hz so bass and
    # quieter upper-register lines both survive dense passages.
    amplitude = np.abs(np.fft.rfft(frame * WINDOW[:, None], axis=0)) * (2 / WINDOW.sum())
    magnitude = np.linalg.norm(amplitude, axis=1)
    peaks, _ = find_peaks(magnitude, height=0.005)
    for low, high, count in [(30, 250, 4), (250, 5000, 8)]:
        candidates = [i for i in peaks if low <= i * RATE / len(WINDOW) < high]
        for i in sorted(candidates, key=magnitude.__getitem__, reverse=True)[:count]:
            left, center, right = np.log(np.maximum(magnitude[i-1:i+2], 1e-12))
            offset = 0.5 * (left - right) / (left - 2 * center + right)
            frequency = (i + offset) * RATE / len(WINDOW)
            pan = np.arctan2(*amplitude[i, ::-1]) * 4 / np.pi - 1
            side = min(range(len(PANS)), key=lambda j: abs(pan - PANS[j]))
            gain = np.exp(center - 0.25 * (left - right) * offset)
            yield f"partial-{side}", round(frequency * 1000), round(float(gain), 3)
    # Parseval power of high frequencies controls a separate noise instrument.
    high = amplitude[round(5500 * len(WINDOW) / RATE):]
    level = np.sqrt(np.sum(high**2) / 3) * 2
    if level >= 0.005:
        yield "percussion", 1000000, round(float(level), 3)


def transcribe(pcm):
    notes = []
    previous = []
    for tick in range(0, len(pcm), HOP):
        stop = min(tick + HOP, len(pcm))
        first = (tick + stop - len(WINDOW)) // 2
        frame = np.zeros((len(WINDOW), 2))
        left, right = max(0, first), min(len(pcm), first + len(WINDOW))
        frame[left-first:right-first] = pcm[left:right]
        current = []
        for name, frequency, gain in voices(frame):
            # Sustain a partial while pitch and level stay close. Restarting
            # every analysis frame would add a 25 Hz pulse to held bass notes.
            matches = [n for n in previous if n["instrument"] == name
                       and abs(n["frequency_millihz"] / frequency - 1) < 0.008
                       and abs(n["velocity"] / gain - 1) < 0.18]
            if matches:
                note = min(matches, key=lambda n: abs(n["frequency_millihz"] - frequency))
                previous.remove(note)
                note["duration"] += stop - tick
            else:
                note = dict(tick=tick, duration=stop-tick, frequency_millihz=frequency,
                            instrument=name, velocity=gain)
                notes.append(note)
            current.append(note)
        previous = current
    return notes


def slice_score(notes, start, end):
    selected = []
    for note in notes:
        left = max(note["tick"], start)
        right = min(note["tick"] + note["duration"], end)
        if right > left:
            selected.append(dict(note, tick=left-start, duration=right-left))
    return dict(format="nw13.instrument-sequence", version=2, tick_rate_hz=RATE,
                duration_ticks=end-start,
                instruments=[instrument(f"partial-{i}", pan) for i, pan in enumerate(PANS)]
                + [instrument("percussion", 0, noise=True)],
                tracks=[dict(id="score", bus="music", notes=selected)],
                budget=dict(max_voices=13, max_memory_bytes=16777216))


def write_song(path, song):
    # Keep one editable JSON object per note in the generated score.
    notes = song["tracks"][0]["notes"]
    header = dict(song, tracks=[dict(id="score", bus="music", notes=[])])
    rows = ",\n".join("        " + json.dumps(n) for n in notes)
    path.write_bytes((json.dumps(header, indent=2).replace('"notes": []',
                     '"notes": [\n' + rows + '\n      ]') + "\n").encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", type=Path, help="write the complete 504-beat sequence")
    parser.add_argument("--experiment", type=Path, help="write editable opt-in partial/noise synthesis data (does not change production)")
    parser.add_argument("--compile-edited", type=Path, help="compile edited experiment JSON to --bank without opening the reference")
    parser.add_argument("--bank", type=Path, help="write the native experimental bank alongside --experiment")
    parser.add_argument("--reference", type=Path, default=MASTER, help="separate copy of the exact pinned offline reference")
    args = parser.parse_args()
    if args.compile_edited:
        if not args.bank or args.full or args.experiment:
            parser.error("--compile-edited takes --bank only")
        import sopho_trajectory
        document = json.loads(args.compile_edited.read_text(encoding="utf-8"))
        args.bank.write_bytes(sopho_trajectory.compile_bank(document))
        return
    if (args.bank and not args.experiment) or (args.full and args.experiment):
        parser.error("--bank requires --experiment; --full and --experiment are exclusive")
    timeline = json.loads((ROOT / "docs/nw20/timeline.json").read_text())
    pcm = decode(args.reference)
    if args.experiment:
        import sopho_trajectory
        score = sopho_trajectory.analyse(pcm, timeline["durationTicks"])
        sopho_trajectory.write_editable(args.experiment, score)
        if args.bank:
            args.bank.write_bytes(sopho_trajectory.compile_bank(score))
        return
    notes = transcribe(pcm)
    if args.full:
        write_song(args.full, slice_score(notes, 0, timeline["durationTicks"]))
        return
    for cue in timeline["primary"]:
        prefix = ROOT / "productions/nw20" / ("c_outro" if cue["store"] == "; outro" else cue["store"])
        if prefix.with_suffix(".production.json").exists():
            write_song(prefix.with_suffix(".song.json"), slice_score(notes, cue["startTick"], cue["endTick"]))


if __name__ == "__main__":
    main()
