"""Optional local comparison against the upstream final CSL. No network or CI enrolment."""
import argparse
import hashlib
import json
from math import cos, sin, tau
from pathlib import Path
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def words(text):
    raw = [int(token.replace(".", ""), 16) for token in re.findall(r"0x[0-9a-f]{4}\.[0-9a-f]{4}", text)]
    return [word - 2**32 if word >= 2**31 else word for word in raw]


def tick(q16):
    sample = -(-q16 * 20045 // 65536)
    return -(-sample * 160 // 147)


def node(source, name):
    return re.search(r"^node " + name + r" .*?(?=^node |^layout |\Z)", source, re.S | re.M)[0].strip()


def recipe(block, key):
    return json.loads(json.loads(re.search(r"^  param " + key + r" (.*)$", block, re.M)[1]))


def matrix(turns):
    sx, sy, sz = [sin(tau * v) for v in turns]
    cx, cy, cz = [cos(tau * v) for v in turns]
    return [[cy*cz, cy*sz, -sy],
            [-cx*sz + sx*sy*cz, cx*cz + sx*sy*sz, sx*cy],
            [sx*sz + cx*sy*cz, -sx*cz + cx*sy*sz, cx*cy]]


def mul(v, m):
    return [sum(v[j] * m[j][i] for j in range(3)) for i in range(3)]


def check_post(source, shot, viewport):
    """Derive the consumer recipe, rather than accepting a similar looking blur."""
    calls = re.findall(r"(?:^|\n)  (FX\w+|Layer2D|LabelChain)\(([^;]*?)\);", shot)
    calls = [(name, args) for name, args in calls if name not in ("FXNop", "LabelChain")]
    require([name for name, _ in calls] == ["FXWideBlur", "FXColor", "FXMerge", "Layer2D"], "post order")
    wide, tint, merge, layer = [args for _, args in calls]
    require(wide.split(",")[2:4] == ["3", "1"] and wide.endswith(",0"), "expected small diamond branch")
    radius, minimum, amplify = words(wide)
    offset = radius
    while offset >= minimum:
        offset //= 2
    taps = []
    while offset < radius:
        first = not taps
        divisor = 4096 if first else 8192  # Q4 input texel, then Q3 pool texel
        require(offset % divisor == 0, "source offset is not representable")
        r = offset // divisor
        row = dict(weight_code=(amplify // 2 if offset * 2 >= radius else 65536) >> 10)
        row["offsets_q4" if first else "offsets_q3"] = [[-r, 0], [r, 0], [0, -r], [0, r]]
        if not first:
            row["kind"] = "xy_eighth"
        taps.append(row)
        offset *= 2
    require(tint.startswith("3,#") and merge.startswith("0,"), "expected subtract color then additive merge")
    rgba = re.search(r"#([0-9a-f]{8})", tint)[1]
    require(words(tint)[:-1] == [65536, 65536, 0, 32768, 32768], "nonidentity tint sampling")
    require(words(merge)[1:] == [65536, 65536, 0, 32768, 32768] and merge.endswith(",0,-1"),
            "nonidentity presentation merge")
    branch = dict(version=7, pool_extent=[128, 64], direct_seed=taps[0], passes=taps[1:],
                  subtract_rgb8=[int(rgba[i:i+2], 16) for i in (2, 4, 6)],
                  tint_gain_code=4 * min(255, max(0, (words(tint)[-1]+65536) >> 10)), merge="add")
    require(recipe(viewport, "rgb_filter") == branch, "source diamond, tint, or merge mismatch")
    require("load blender;" in shot and layer.startswith("#ffffffff,") and
            "MatBase(0,12290,2,0,#ffff8080);\n  Flat(#00ffffff);" in source, "white multiply material")
    layer_words = words(layer)
    require(layer_words[4:] == [0,0,65536,65536,65536,65536,65536,0,32768,32768], "layer coordinates")
    curve = re.search(r"Spline\(4,([^;]*);\s*((?:SplineKey4\([^;]+;\s*)+)store Spline_81;", source)
    keys = [words(row) for row in re.findall(r"SplineKey4\(([^;]+);", curve[2])]
    require(all(row[4] == 0 for row in keys), "unexpected layer alpha animation")
    base = words(re.search(r"^  zusammenbruch2_blend\.color = (.*);$", source, re.M)[1])
    require(base[3] == 65280, "opaque initial layer")
    color = dict(version=1, base_q16=base[:3], tension_q16=words(curve[1])[0],
                 continuity_q16=words(curve[1])[1], keys=[[row[0], row[1:4]] for row in keys])
    require(recipe(viewport, "screen_layers") == dict(version=3, layers=[
        dict(blend="multiply", rect_q16=layer_words[:4], color=color)]), "source layer or spline mismatch")


def check(upstream, graph):
    data = upstream.read_bytes()
    require(hashlib.sha256(data).hexdigest() == "11ef6a83302afd02cd702725558eb5886932f96b79d0deee246ed5b6512b5aeb",
            "expected the pinned final 1.01 CSL, not a party-version script")
    src = data.decode("latin1")
    rows = sorted((words(a)[0], words(b)[0], name) for a, b, name in re.findall(
        r"t0=(0x[\da-f.]+);t1=(0x[\da-f.]+);if\(\(SystemBeat>=t0\) & \(SystemBeat<t1\)\)"
        r"\s*\{[^}]*?load (\w+); RenderChain\(\);", src))
    require(len(rows) == 29 and all(a[1] == b[0] for a, b in zip(rows, rows[1:])), "source cut continuity")
    a, b, name = rows[23]
    require(name == "zusammenbruch2" and rows[-1][1] == 443 * 65536 + 24576, "source cut identity")
    text = graph.read_text(encoding="utf-8")
    room_present = "node room_motion " in text
    origin = (-12, 19, 23) if room_present else (0, 0, 0)
    cam = recipe(node(text, "camera"), "recipe")
    require(cam["clock"] == {"numerator": 147, "denominator": 160, "samples_per_beat": 20045}, "clock")
    require(cam["windows"] == [dict(local_begin=0, local_end=tick(b)-tick(a), master_begin=tick(a),
                                    cut_begin_q16=a, cut_end_q16=b)], "master cut was shifted")
    for field, register, spline in (("position", "campos", 79), ("euler_radians", "camrot", 80)):
        init = re.search(r"^  zusammenbruch2_cam\." + register + r" = \[([^\]]+)\]", src, re.M)[1]
        curve = re.search(r"Spline\(3,([^;]*);\s*((?:SplineKey3\([^;]+;\s*)+)store Spline_" +
                          str(spline) + ";", src)
        t, c = words(curve[1])
        keys = [words(row) for row in re.findall(r"SplineKey3\(([^;]+);", curve[2])]
        expected = dict(version=1, base_q16=words(init), keys=[[row[0], row[1:]] for row in keys],
                        tension_q16=t, continuity_q16=c)
        if field == "position":
            expected["base_q16"] = [q - o*65536 for q, o in zip(expected["base_q16"], origin)]
        require(cam[field] == expected, "source mismatch: " + field)
    require(cam["euler_radians"]["keys"][0][1][2] == 0x5000, "source entry roll")
    shot = src[src.index("  load z1;", src.index("  store zusammenbruch;")):src.index("  store zusammenbruch2;")]
    for rule, part, index in ((r"load kissen;\s*TransScene\(([^;]+);", "pillow_motion", 1),
                              (r"AddScene\(\);\s*TransScene\(([^;]+);\s*Viewport", "common", 0)):
        raw = words(re.search(rule, shot)[1])
        transform = recipe(node(text, part), "transforms")["stages"][index]
        if part == "common":
            raw[-3:] = [q - o*65536 for q, o in zip(raw[-3:], origin)]
        actual = [v for field in ("scale", "rotation_turns", "translation") for v in transform[field]]
        require(actual == [n / 65536 for n in raw], "source placement: " + part)
    if room_present:
        check_post(src, shot, node(text, "viewport"))
        init = re.search(r"TransScene\(([^;]+);\s*LabelScene\(3\);\s*store walk_scene_room;", src)
        for label, opname in ((init, "room_motion"), (re.search(r"load walk_scene_room;\s*TransScene\(([^;]+);", shot), "room_outer")):
            transform = recipe(node(text, opname), "transforms")["stages"][0]
            actual = [v for field in ("scale", "rotation_turns", "translation") for v in transform[field]]
            require(actual == [n / 65536 for n in words(label[1])], "source room SRT: " + opname)
        curve = recipe(node(text, "room_motion"), "transforms")["rotation_curve"]
        cb = re.search(r"Spline\(3,([^;]*);\s*((?:SplineKey3\([^;]+;\s*)+)store Spline_78;", src)
        ks = [words(row) for row in re.findall(r"SplineKey3\(([^;]+);", cb[2])]
        rot = words(re.search(r"^  zusammenbruch2_walk_room_anim\.rotate = (.*);$", src, re.M)[1])
        require(curve == dict(version=1, base_q16=rot, keys=[[row[0], row[1:]] for row in ks],
                              tension_q16=words(cb[1])[0], continuity_q16=words(cb[1])[1]), "source room animation")
    common = recipe(node(text, "common"), "transforms")["stages"][0]
    originals = re.findall(r"LightScene\(([^;]+);", shot)
    require(len(originals) == 3, "expected three source lights")
    for i, original in enumerate(originals):
        light = node(text, "light_" + str(i))
        mode = original.rsplit("],", 1)[1].split(",", 1)[0]
        require(("nw.light.directional@4" if mode == "2" else "nw.light.point@3") in light, "light type")
        transforms = [[n/65536 for n in words(a)] for a in re.findall(r"\[([^\]]+)\]", original)]
        outer = matrix(common["rotation_turns"])
        if mode == "2":
            name, expected = "direction", mul(matrix(transforms[1])[2], outer)
        else:
            name = "position"
            expected = [v+t for v, t in zip(mul(transforms[2], outer), common["translation"])]
        actual = list(map(float, re.search(r"^  param "+name+r" (.*)$", light, re.M)[1].split()))
        require(all(abs(a-b) < 0.00001 for a, b in zip(actual, expected, strict=True)), "light " + name)
        for field, color in zip(("color" if mode == "2" else "diffuse", "ambient", "specular"),
                                re.findall(r"#[\da-f]{8}", original), strict=True):
            rgb = [int(color[n:n+2], 16)/256 for n in (7, 5, 3)]
            require(list(map(float, re.search(r"^  param "+field+r" (.*)$", light, re.M)[1].split())) == rgb,
                    "source light channel order")
    require("nw.audio." not in text and "nw.film.score" not in text, "unexpected audio source")
    return (f"{len(rows)} contiguous source cuts; {rows[23][2]} [{tick(a)}, {tick(b)}); camera, placement and lights match"
            + ("; three diamond stages, tint, merge and spline 81 match" if room_present else ""))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csl", type=Path)
    parser.add_argument("--graph", type=Path, default=None)
    args = parser.parse_args()
    for graph in ([args.graph] if args.graph else [Path(__file__).with_name(name) for name in
                                                   ("viewport.nwgraph", "room-and-pillow.nwgraph")]):
        print(graph.name + ": " + check(args.csl, graph))
