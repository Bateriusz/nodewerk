"""Materialize one independent editable silent Candytron prefix; never modify a master."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
STUDIES = HERE.parent
ROOT = next(parent for parent in HERE.parents if (parent / "tools/nw13_audio.py").is_file())
SAMPLE = ROOT / "samples/candytron"
sys.path.insert(0, str(ROOT / "tools"))
import nw13_audio

MASTER_SHA = "0122dc8dbd4e0d3d1700c451a0b99ef5a7384f9b19b8c6c38d7b249e52fc5977"
CHILD_SET_SHA = "4077c707a84a1e2eed36ac60a1a39ae964197f8e34ca75677ca584851023f437"
BASE_END = 5410787
# Sixteenth-beats of the half-open right edge, not rounded frame counts.
ADDITIONS = (
    (254*16, "global38.nwgraph", "zusammenbruch2/room-and-pillow.nwgraph",
     "117f868243f7ef15c7451a523e5328ebdc83d516447186ca8651252afd7732d3",
     "24 zusammenbruch2 - room, pillow and filtered pass"),
    (4237, "global39.nwgraph", "zusammenbruch3/collapsed-room.nwgraph",
     "c19d4e0207e6154ba87098d3db728eaf40509af7fad9b74afdfe8b0efbb4ef20",
     "25 zusammenbruch3 - turning room"),
)


def checked(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"source mismatch: {path.name}")
    return data


def prepare(cuts, out):
    if cuts not in (23, 24, 25):
        raise ValueError("supported cut counts: 23, 24, 25")
    text = checked(SAMPLE / "candytron.nwgraph", MASTER_SHA).decode()
    names = sorted(set(re.findall(r'^  param production "([^"]+)"$', text, re.M)))
    children = {name: (SAMPLE / name).read_bytes() for name in names}
    roster = "".join(f"{n} {sha256(b).hexdigest()}\n" for n,b in children.items())
    if sha256(roster.encode()).hexdigest() != CHILD_SET_SHA:
        raise ValueError("original 23-cut dependency changed; requalify the baseline")
    cursor, nodes, layout = BASE_END, [], []
    for i, (beat16, name, rel, digest, label) in enumerate(ADDITIONS[:cuts-23], 24):
        children[name] = checked(STUDIES / rel, digest)
        den = 16 * 44100
        end = (beat16 * 20045 * 48000 + den - 1) // den
        nodes.append(f'node clip_{i} nw.film.clip@1.0.0 frequency=initialization residency=logical\n'
                     f'  param label "{label}"\n  param production "{name}"\n'
                     f'  param duration {end-cursor}\n  param local_start 0\n'
                     f'  input previous clip_{i-1}.out\n\n')
        layout.append(f"layout clip_{i} {222*i} 110\n")
        cursor = end
    # The published sample has audible markers. Do not copy its score or
    # accidentally leave twenty-three audible markers behind: one inert timing note.
    song = {"format":"nw13.instrument-sequence","version":2,"tick_rate_hz":48000,
            "duration_ticks":cursor,"instruments":[{"id":"tone","waveform":"sine",
            "gain":0,"pan":0,"seed":4,"filter":{"type":"one_pole_lowpass","cutoff_hz":8000},
            "envelope":{"attack_ticks":24,"decay_ticks":0,"sustain":1,"release_ticks":48}}],
            "tracks":[{"id":"clock_only","bus":"music","notes":[{"tick":0,"duration":24,
            "instrument":"tone","frequency_millihz":330000,"velocity":0}]}]}
    digest = sha256(nw13_audio.compile_to_nwas(song)).hexdigest()
    text = (text.replace("# Candytron master: connected experimental environments on a synthetic score.",
                         f"# Candytron experiment: silent, editable {cuts}-cut prefix (not a release).")
            .replace("node title_start", "".join(nodes)+"node title_start")
            .replace("input clips clip_23.out", f"input clips clip_{cuts}.out")
            .replace("neutral-clock.song.json", "silent-clock.song.json")
            .replace("bb6e3120d26569a911803b1510729506c3a66517aa0d6497c70bffeb125599b7", digest)
            .replace("layout compose 5328 165", "".join(layout)+f"layout compose {222*(cuts+1)} 165"))
    # Refuse an occupied path, including any shipping checkout. Prepare in a new directory.
    out.mkdir(exist_ok=False)
    for name, data in children.items():
        (out / name).write_bytes(data)
    (out / "silent-clock.song.json").write_bytes((json.dumps(song, indent=2)+"\n").encode())
    (out / "candytron.nwgraph").write_bytes(text.encode())
    print(f"{cuts} cuts; end {cursor}; silent NWAS {digest}; master {sha256(text.encode()).hexdigest()}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cuts", type=int, choices=[23, 24, 25])
    cli.add_argument("new_directory", type=Path)
    args = cli.parse_args()
    prepare(args.cuts, args.new_directory)
