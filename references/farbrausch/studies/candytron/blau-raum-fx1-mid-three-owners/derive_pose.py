"""Global42 source midpoint: actual three owners and both co-moving point lights."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "blau-raum-fx1-entry-three-owners"
ROOT = next(p for p in HERE.parents if (p / "tools/nw06_source_tcb.py").is_file())
sys.path[:0] = [str(HERE.parent / "sprung-room"), str(ROOT / "tools")]
from check_room import Q, encode, field, matrix, mul, node, parameter, parameters, require, source_bytes, tick, words
from nw06_exact_float import normal_value, round_ratio
from nw06_source_tcb import read_curve, evaluate_q16


def get(text, key):
    return json.loads(json.loads(re.search(rf"(?m)^  param {key} (.*)$", text)[1]))


def constant(q):
    return dict(version=1, keys=[[0, [0, 0, 0]]], base_q16=list(q), tension_q16=0, continuity_q16=0)


def eval_source(curve, phase):
    return evaluate_q16(read_curve(curve, "Global42", result_bound=128), phase)


def source_position(curve, phase, *, discard_guard=False):
    # Authoring-time first-segment evaluation. Source Spline108 has a guard
    # at phase 68608, outside the stock runtime curve-key domain. Keep its
    # effect on the preceding segment tangent; never alter runtime admission.
    keys = curve["keys"]
    require([k[0] for k in keys] == [0, Q, 68608] and
            curve["tension_q16"] == curve["continuity_q16"] == 0 and
            0 <= phase <= Q, "original zero-T/C interval and tangent guard")
    t = Fraction(normal_value(Fraction(phase, Q)))
    result = []
    for a, b, after, base in zip(keys[0][1], keys[1][1], keys[2][1],
                                  curve["base_q16"], strict=True):
        a, b, after = (Fraction(value, Q) for value in (a, b, after))
        delta = b - a
        outgoing = delta
        incoming = delta if discard_guard else Fraction(Q, 68608) * (after - a)
        coeff = [Fraction(normal_value(v)) for v in
                 (a, outgoing, 3 * delta - 2 * outgoing - incoming,
                  outgoing + incoming - 2 * delta)]
        value = coeff[-1]
        for c in reversed(coeff[:-1]):
            value = Fraction(normal_value(value * t))
            value = Fraction(normal_value(value + c))
        result.append(base + round_ratio(value.numerator * Q, value.denominator))
    return result


def build(csl):
    old = (BASE / "entry.nwgraph").read_text()
    require(sha256(old.encode()).hexdigest() == "4b08a544f204295deb90e0610ee0771a7ef3cac8932a33287a4cc5e2118dd1d4",
            "previous authenticated three-owner source graph")
    source = source_bytes(csl, "CSL").decode("latin1")
    shot = source.split("  store water;", 1)[1].split("  store blau_raum_fx1;", 1)[0]
    cut = re.search(r"t0=(0x0108\.d000);t1=(0x0118\.0000);[^\n]*\n  \{([^}]+)}", source)
    lo, hi = words(cut[1] + "," + cut[2])
    require("load blau_raum_fx1; RenderChain();" in cut[3] and
            "Babe(\"babe.mesh\",19,[39,39],0x0000.0000,1);" in shot, "original static actor and callback")
    owner = "blau_raum_fx1_schwimm"
    require(f"load blau_raum_fx1; FindLabel(39); store {owner};" in source, "source parent owner")
    def prop(name, spline):
        require(f"load Spline_{spline}; {owner}.{name} = {owner}.{name} + SplineCalc3(time);" in cut[3],
                "source common transform callback")
        return field(source, spline, 3, words(re.search(rf"^  {owner}\.{name} = (.*);$", source, re.M)[1]))
    rotation, position = prop("rotate", 107), prop("translate", 108)
    target = tick((lo + hi) // 2)
    beat = (target * 147 // 160) * Q // 20045
    phase = (beat - lo) * Q // (hi - lo)
    require(lo < beat < beat + 1 < hi and phase == 32768 and
            (tick(beat), tick(beat + 1)) == (target, target + 1), "exact one-tick source span")
    rot = eval_source(rotation, phase)
    pos = source_position(position, phase)
    wrong = source_position(position, phase, discard_guard=True)
    require(wrong != pos, "out-of-window source guard makes the retained tangent distinct")
    common = get(node(old, "common"), "transforms")
    stage, = common["stages"]
    require(stage["scale"] == [1, 1, 1], "source pure rigid common parent")
    stage["rotation_turns"] = [v / Q for v in rot]
    stage["translation"] = [v / Q for v in pos]
    basis = matrix(stage["rotation_turns"])
    camera = get(node(old, "camera"), "recipe")
    camera["windows"] = [dict(local_begin=0, local_end=1, master_begin=target,
                              cut_begin_q16=beat, cut_end_q16=beat + 1)]
    layers = get(node(old, "viewport"), "screen_layers")
    for item in layers["layers"]:
        item["color"] = constant(eval_source(item["color"], phase))
    edits = {"camera": parameter(node(old, "camera"), "recipe", encode(camera)),
             "common": parameter(node(old, "common"), "transforms", encode(common)),
             "viewport": parameter(parameter(node(old, "viewport"), "duration_ticks", "1"),
                                   "screen_layers", encode(layers))}
    roles = []
    for i, light in enumerate(parameters("LightScene", shot)):
        _, local_pos = [words(v) for v in re.findall(r"\[([^\]]+)\]", light)][1:]
        kind = int(light.split("],")[-1].split(",")[0])
        require(kind == 0, "source point light")
        key = f"light_{i}"
        value = [x + y for x, y in zip(mul([v / Q for v in local_pos], basis),
                                         stage["translation"], strict=True)]
        roles.append(kind)
        edits[key] = parameter(node(old, key), "position", " ".join(map(str, value)))
    require(roles == [0, 0], "source point light roster")
    for key, value in edits.items():
        old = old.replace(node(old, key), value)
    return old, dict(master_tick=target, phase_q16=phase, rotation_q16=list(rot),
                     translation_q16=pos, discarded_guard_translation_q16=wrong,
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
        require(graph == (HERE / "mid-three-owners.nwgraph").read_text(), "derived graph mismatch")
        print(receipt)
