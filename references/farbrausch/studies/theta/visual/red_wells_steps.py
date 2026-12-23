"""Prepare the Red Wells byte-step variant of the editable #410 study.

The normal study and production inputs remain untouched. Re-run the exact
source check by passing the pinned Farbrausch final 1.01 .k file.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shlex
import struct
import tempfile

import prepare

NAME = "red_wells.nwgraph"
PREIMAGE = "035702ca13c3a5aa91a6b204b7637a6179a2c26d2fde3c59ae65b4793bf77e9b"
OUTPUT = "632383be0885aa984a6409c747ded7065ed2593af44b35d7342c7df6999a2fb7"
PROJECT = "abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48"
BEGIN, DURATION = 1669566, 667826
EVENTS = (
    (240136, 524, 80, 82, "677404b9efd6fcca0d50adf9a5f67e594ba87a4930127cc346d686914ad180b8"),
    (246308, 529, 110, 112, "f447ff67aca961d6e39c9aec46fa4ca2289eee493bda2ed98840772c4bbe866b"),
)


def verify_source(project: Path) -> None:
    raw = project.read_bytes()
    if sha256(raw).hexdigest() != PROJECT:
        raise ValueError("expected the pinned Theta final 1.01 project")
    for offset, gate, lo, hi, digest in EVENTS:
        if sha256(raw[offset:offset+108]).hexdigest() != digest or struct.unpack_from(
            "<5I", raw, offset
        ) != (gate, lo << 16, hi << 16, 0, 0x3f800000):
            raise ValueError("Red Wells event record differs")


def code(tick: int) -> int:
    if not 0 <= tick < DURATION:
        raise ValueError("Red Wells clip is half-open")
    # 138 BPM, 48 kHz, original 16:16 beat counter. In these two windows
    # integer truncation matches the original binary32 phase and byte store.
    beat = (BEGIN + tick) * 5888 // 1875
    if 80 << 16 <= beat < 82 << 16:
        return 255 * ((82 << 16) - beat) // (2 << 16)
    if 110 << 16 <= beat < 112 << 16:
        return 255 * (beat - (110 << 16)) // (2 << 16)
    return 0


def apply(source: str) -> str:
    if sha256(source.encode()).hexdigest() != PREIMAGE:
        raise ValueError("expected the exact prepared Red Wells peer")
    lines = source.splitlines(keepends=True)
    index, = (i for i, line in enumerate(lines) if line.startswith("  param production "))
    row = json.loads(shlex.split(lines[index])[2])
    layer = row["screen_layers"]["layers"][0]
    if layer["blend"] != "subtract" or layer["rect_q16"] != [0, 0, 65536, 65536]:
        raise ValueError("unexpected Red Wells first layer")
    keys, previous = [], None
    for tick in range(DURATION):
        value = code(tick)
        if value != previous:
            keys.append({"tick": tick, "value_q16": [256 * value] * 3})
            previous = value
    layer["offset_track"] = {"interpolation": "step", "keys": keys}
    nested = json.dumps(row, sort_keys=True, separators=(",", ":"))
    lines[index] = "  param production " + json.dumps(nested) + "\n"
    result = "".join(lines)
    if len(keys) != 509 or sha256(result.encode()).hexdigest() != OUTPUT:
        raise ValueError("Red Wells output differs from the verified editable graph")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory outside the source tree")
    parser.add_argument("--project", type=Path, help="optional pinned final 1.01 source file")
    args = parser.parse_args()
    if args.project is not None:
        verify_source(args.project)
    # Verify transformation privately before ordinary staging writes any output.
    source = (prepare.THETA / NAME).read_text(encoding="utf-8")
    corrected = apply(prepare.matte_peers.apply(NAME, source))
    graph = prepare.prepare(args.output, exact_subtract=False)
    peer = graph.parent / NAME
    if sha256(peer.read_bytes()).hexdigest() != PREIMAGE:
        raise ValueError("ordinary staging output differs from the verified preimage")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                     dir=graph.parent, delete=False) as handle:
        pending = Path(handle.name)
        handle.write(corrected)
    pending.replace(peer)  # replace only the file just created by this command
    print(graph)


if __name__ == "__main__":
    main()
