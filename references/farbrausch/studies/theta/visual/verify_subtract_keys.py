"""Off-catalog check of the actual six staged peers against the original event records."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import Struct
import sys

import prepare

ROOT = prepare.SAMPLES.parent
sys.path.insert(0, str(ROOT / "tools"))
import film_screen_layers
import nw03_compiler
import nw20_composition

PROJECT = "abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48"
F32 = Struct("<f")


def f(x):
    return F32.unpack(F32.pack(x))[0]


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def layer(path, duration):
    rows = path.read_text(encoding="utf-8").splitlines()
    for prefix in ("  param production ", "  param screen_layers "):
        for row in rows:
            if row.startswith(prefix):
                raw = json.loads(json.loads(row[len(prefix):]))
                if prefix.endswith("production "):
                    raw = raw.get("screen_layers", {})
                if raw:
                    full, = (l for l in film_screen_layers.parse(raw, duration)
                             if l.rect == (0,0,65536,65536) and l.blend == "subtract")
                    return full
    raise ValueError("no full-frame subtract in " + str(path))


def verify(project, master):
    original = project.read_bytes()
    check(sha256(original).hexdigest() == PROJECT, "wrong final 1.01 input")
    doc = nw03_compiler.load_graph(master)
    film = nw20_composition.read(doc)
    check((len(film.clips), len(film.titles), film.end, film.score_end) ==
          (13, 2, 7346087, 7346087), "wrong master")
    ledger = json.loads((prepare.THETA / "timeline.json").read_text(encoding="utf-8"))
    picked = [r for r in ledger["transition_source"]["events"] if r["ops"][0] in (524,529)]
    check({r["event"] for r in picked} == {15,16,17,18,71,72,74,75,76,77}, "wrong event inventory")
    counts = {}
    seen = wrong = 0
    for row in picked:
        a, b = row["source_bytes"]
        raw = original[a:b]
        check(sha256(raw).hexdigest() == row["event_sha256"], "incorrect original event")
        gate, first, last, phase0, phase1 = Struct("<IIIII").unpack_from(raw)
        check((gate, first, last, phase0, phase1) ==
              (row["ops"][0], row["beats"][0]<<16, row["beats"][1]<<16, 0, 0x3f800000),
              "unexpected original phase or gate")
        begin, end = row["samples"]
        peer = row["child"] + ".nwgraph"
        cue, = (c for c in film.clips if c.target == peer and c.start <= begin < end <= c.end)
        current = layer(master.parent / peer, cue.end - cue.start)
        prior = layer(prepare.THETA / peer, cue.end - cue.start)
        num_wrong = 0
        for t in range(begin, end):
            beat = (t * 138 * 65536) // (48000 * 60)
            phase = f((beat - first) / (last - first))
            val = int(f(255 * (f(1-phase) if gate == 524 else phase)))
            local = t - cue.start + cue.local_start
            check(current.codes(local) == (val,)*3, f"{peer}: wrong code at {t}")
            num_wrong += prior.codes(local)[0] != val
        check(num_wrong != 0, "missing negative control " + peer)
        # Boundary and neutral values away from other events. The test addresses
        # only this channel, not other genuine Screen passes in Orbital Transit.
        for t in (begin-1, end):
            if cue.start <= t < cue.end:
                check(current.codes(t - cue.start + cue.local_start) == (0,0,0), "leaked fade")
        counts[str(row["event"])] = (end-begin, num_wrong)
        seen += end-begin
        wrong += num_wrong
    check(seen == 417390, "incomplete coverage")
    return dict(active_samples=seen, previous_differing_samples=wrong, by_event=counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("original", type=Path)
    p.add_argument("staged_master", type=Path)
    args = p.parse_args()
    print(json.dumps(verify(args.original, args.staged_master), indent=2))
