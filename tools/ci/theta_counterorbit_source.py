"""Historical six-box Counterorbit regeneration from pinned #206 motion.

Run with the source revision recorded by its original receipt. The complete
RDL7 sample uses theta_ordered_surfaces_source.py and a different source oracle.
"""

from argparse import ArgumentParser
from bisect import bisect_left
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import nw06_retained_motion as motion


STOCK = "2d47e79c054aa886158f59f47f54b16e7efde9619c876f228128e6b3697ba071"
AFFINE = "d9c5360d8cc30ebd150b0ca36405178fb59319c8fc6b9967c698126f16a2db08"
AFFINE_PATH = ROOT / "fixtures/graphs/channels15/source-two-group.nwgraph"
DURATION = 333913
CLOCK = {"numerator": 5888, "denominator": 1875, "remainder": 1370, "offset": 2, "span": 1048576}
WRAPS = (41739, 83478, 125217, 166956, 208695, 250434, 292174)
STEP = struct.unpack("<f", bytes.fromhex("e7fb293e"))[0]
RADIUS = 4.625


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def parse_affine(raw):
    require(sha256(raw).hexdigest() == AFFINE, "Counterorbit affine authority differs from the selected #206 source")
    # Inspect the two known affine declarations in this pinned reference. The
    # retained renderer's remaining declarations are outside this source edit.
    lines = raw.decode("utf-8").splitlines()
    def affine(name):
        index, = (i for i, line in enumerate(lines) if line.startswith(f"node {name} nw.scene.affine@2.0.0 "))
        prefix = "  param transforms "
        require(lines[index + 1].startswith(prefix), "missing selected affine transform")
        return json.loads(json.loads(lines[index + 1][len(prefix):]))

    common, auxiliary = affine("common"), affine("motion_aux")
    require(common["clock"] == auxiliary["clock"] == CLOCK, "Counterorbit event clock differs")
    return common, auxiliary


def crossings(term, *, subdivide=False):
    phase = term["phase"]
    multiplier, offset = phase["multiply"], phase["add"]
    knots = term["keys"]
    selected = {0, DURATION - 1}
    for cycle in range(multiplier + 1):
        for index, (phase_end, value) in enumerate(knots):
            preceding, start_value = knots[max(index - 1, 0)]
            subdivisions = max(1, math.ceil(abs(value[1] - start_value[1]) * math.tau / .020)) if subdivide else 1
            for step in range(subdivisions):
                boundary = (cycle + phase_end - (phase_end - preceding) * step / subdivisions - offset) / multiplier
                tick = bisect_left(range(DURATION), boundary, key=lambda t: motion.phase_value(CLOCK, t, DURATION)[1])
                if 0 < tick < DURATION:
                    selected.add(tick)
                    if step == 0:
                        selected.add(tick - 1)
    return selected


def replace_scene(raw, edit):
    prefix = b"  param scene "
    lines = raw.splitlines(keepends=True)
    index, = (i for i, line in enumerate(lines) if line.startswith(prefix))
    original = json.loads(lines[index][len(prefix):])
    scene = json.loads(original)
    edit(scene)
    encoded = json.dumps(scene, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    lines[index] = prefix + json.dumps(encoded, ensure_ascii=False).encode("utf-8") + b"\n"
    return b"".join(lines)


def restore_stock(raw):
    def remove(scene):
        outer = scene["objects"][9:]
        require([row["id"] for row in outer] == ["outer_" + str(index) for index in range(6)],
                "Counterorbit actor inventory differs")
        for row in outer:
            tracks = row.pop("tracks")
            require([track["channel"] for track in tracks] == ["transform.position", "transform.rotation"],
                    "Counterorbit actor tracks differ")

    stock = replace_scene(raw, remove)
    require(sha256(stock).hexdigest() == STOCK, "removing the added tracks did not recover exact stock Counterorbit bytes")
    return stock


def generate(stock, reference):
    require(sha256(stock).hexdigest() == STOCK, "regeneration requires the exact stock Counterorbit source")
    common, auxiliary = parse_affine(reference)
    turn, pulse = auxiliary["stages"][0]["terms"]
    echo, offset_echo = common["stages"][0]["terms"]
    require(turn["keys"][-1][1][1] == STEP, "original six-copy step differs")
    rotation_ticks = sorted(crossings(turn))
    position_ticks = sorted(crossings(turn, subdivide=True) | crossings(pulse) | crossings(echo) | crossings(offset_echo))
    require(len(position_ticks) == 696 and len(rotation_ticks) == 48
            and all({t - 1, t} <= set(rotation_ticks) for t in WRAPS), "unexpected Counterorbit track key inventory")

    controls = {}
    for tick in sorted(set(position_ticks) | set(rotation_ticks)):
        q, _, ((_, rotation, lift),) = motion.evaluate(auxiliary, tick, DURATION)
        _, _, ((_, _, common_lift),) = motion.evaluate(common, tick, DURATION)
        controls[tick] = q // 131072, rotation[1], struct.unpack("<f", struct.pack("<f", lift[1] + common_lift[1]))[0]

    def key(tick, value):
        return {"tick": tick, "value": [round(x, 7) if x else 0 for x in value], "interpolation": "linear"}

    def add(scene):
        require(scene["duration_ticks"] == DURATION and len(scene["objects"]) == 15, "unexpected stock Counterorbit scene")
        for index, obj in enumerate(scene["objects"][9:]):
            require(obj["id"] == f"outer_{index}" and "tracks" not in obj, "unexpected stock box")
            position, rotation = [], []
            for tick in position_ticks:
                period, turn, lift = controls[tick]
                angle = ((index + period) % 6 * STEP + turn) * math.tau
                position.append(key(tick, (RADIUS * math.cos(angle), .5 + lift, -RADIUS * math.sin(angle))))
            for tick in rotation_ticks:
                period, turn, _ = controls[tick]
                rotation.append(key(tick, (0, 360 * ((index + period) % 6 * STEP + turn), 0)))
            obj["tracks"] = [{"channel": "transform.position", "keys": position},
                             {"channel": "transform.rotation", "keys": rotation}]

    authored = replace_scene(stock, add)
    require(restore_stock(authored) == stock, "generated Counterorbit changed protected source content")
    return authored


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--stock", type=Path, default=ROOT / "samples/theta/counterorbit.nwgraph")
    parser.add_argument("--affine-source", type=Path, default=AFFINE_PATH)
    args = parser.parse_args()
    stock = args.stock.read_bytes()
    if sha256(stock).hexdigest() != STOCK:
        stock = restore_stock(stock)
    authored = generate(stock, args.affine_source.read_bytes())
    with args.output.open("xb") as stream:
        stream.write(authored)


if __name__ == "__main__":
    main()
