"""One exact source-clock Global44 sample with both original moving light owners."""
import argparse
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "blau-raum-fx5-room"
ROOT = next(p for p in HERE.parents if (p / "tools/nw06_source_tcb.py").is_file())
sys.path[:0] = [str(BASE), str(ROOT / "tools")]
from derive_room import derive
from check_room import Q, encode, matrix, mul, node, parameter, parameters, require, source_bytes, tick, words, field
from nw06_source_tcb import read_curve, evaluate_q16


def evaluate(curve, phase):
    return evaluate_q16(read_curve(curve, "Global44 curve", result_bound=128), phase)


def constant(q):
    return dict(version=1, keys=[[0, [0, 0, 0]]], base_q16=list(q), tension_q16=0, continuity_q16=0)


def get(text, key):
    return json.loads(json.loads(re.search(rf"(?m)^  param {key} (.*)$", text)[1]))


def build(csl):
    old = (BASE / "room.nwgraph").read_text()
    require(derive(csl) == old, "authenticated original Global44 room")
    source = source_bytes(csl, "CSL").decode("latin1")
    shot = source.split("  store blau_raum_fx1;", 1)[1].split("  store blau_raum_fx5;", 1)[0]
    camera = get(node(old, "camera"), "recipe")
    full, = camera["windows"]
    lo, hi = full["cut_begin_q16"], full["cut_end_q16"]
    # Earliest exact sample for the midpoint, without restarting source curves.
    target = tick(312 * Q)
    beat = (target * 147 // 160) * Q // 20045
    phase = (beat - lo) * Q // (hi - lo)
    require(lo < beat < beat + 1 < hi and phase == 32768 and
            (tick(beat), tick(beat + 1)) == (target, target + 1), "exact one-tick source span")
    camera["windows"] = [dict(local_begin=0, local_end=1, master_begin=target,
                              cut_begin_q16=beat, cut_end_q16=beat + 1)]
    eye = evaluate(camera["position"], phase)
    camera["position"] = constant(eye)
    camera["euler_radians"] = constant(evaluate(camera["euler_radians"], phase))
    common = get(node(old, "common"), "transforms")
    rot = evaluate(common.pop("rotation_curve"), phase)
    stage, = common["stages"]
    require(stage["scale"] == [1, 1, 1], "source parent rigid scale")
    stage["rotation_turns"] = [v / Q for v in rot]
    basis = matrix(stage["rotation_turns"])
    rig_base = words(re.search(r"^  blau_raum_fx5_licht.rotate = (.*);$", source, re.M)[1])
    rig = field(source, 93, 3, rig_base)
    angle = evaluate(rig, phase)
    layers = get(node(old, "viewport"), "screen_layers")
    for item in layers["layers"]:
        item["color"] = constant(evaluate(item["color"], phase))
    edits = {"camera": parameter(node(old, "camera"), "recipe", encode(camera)),
             "common": parameter(node(old, "common"), "transforms", encode(common)),
             "viewport": parameter(parameter(node(old, "viewport"), "duration_ticks", "1"),
                                   "screen_layers", encode(layers))}
    roles = []
    for i, light in enumerate(parameters("LightScene", shot)):
        angles, pos = [words(v) for v in re.findall(r"\[([^\]]+)\]", light)][1:]
        kind = int(light.split("],")[-1].split(",")[0])
        key = f"light_{i}"
        if i == 0:
            require(kind == 0, "source point light")
            role = "position"
            value = [x + y for x, y in zip(mul([v / Q for v in pos], basis),
                                             stage["translation"], strict=True)]
        else:
            require(i == 1 and kind == 2 and rig_base == angles, "source directional Label41")
            role = "direction"
            value = mul(matrix([v / Q for v in angle])[2], basis)
        roles.append((kind, role))
        edits[key] = parameter(node(old, key), role, " ".join(map(str, value)))
    require(roles == [(0, "position"), (2, "direction")], "source ordered light roster")
    for key, value in edits.items():
        old = old.replace(node(old, key), value)
    return old, dict(master_tick=target, phase_q16=phase, eye_q16=list(eye),
                     rotation_q16=list(rot), directional_q16=list(angle),
                     layers=[item["color"]["base_q16"] for item in layers["layers"]])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--emit", action="store_true")
    args = cli.parse_args()
    graph, receipt = build(args.source)
    if args.emit:
        print(graph, end="")
    else:
        require(graph == (HERE / "mid-rig.nwgraph").read_text(), "derived graph mismatch")
        print(receipt)
