"""Re-author the Gen9 camera pulse, headlight and 16:9 presentation optics."""
import argparse
from bisect import bisect_right
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import shlex
import struct

import source_pose

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[4] / "samples/theta/generation9.nwgraph"
START, END = 6678261, 667826
CURVES = {"echo2": (251388, 251584), "stompecho": (254732, 254964)}
PIN = "abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48"
FLOAT = struct.Struct("<f")


def f32(x):
    return FLOAT.unpack(FLOAT.pack(x))[0]


def curves(project):
    raw = Path(project).read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("expected the pinned Theta final 1.01 project")
    result = {}
    for name, (start, end) in CURVES.items():
        data = raw[start:end]
        kind, dimensions, interpolation, reserved, label = struct.unpack_from("<5I", data)
        if (kind, dimensions, interpolation, reserved) != (0, 3, 1, 0) or data[20:20+label] != name.encode():
            raise ValueError("expected the original three-channel linear spline")
        pos = 20 + (label + 3) // 4 * 4
        for axis in range(3):
            count, reserved = struct.unpack_from("<2I", data, pos)
            pos += 8
            rows = tuple(struct.iter_unpack("<2f", data[pos:pos+count*8]))
            if reserved or len(rows) != count or any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
                raise ValueError("unexpected source curve keys")
            if axis == 1:
                result[name] = rows
            pos += count * 8
        if pos != len(data):
            raise ValueError("unexpected curve extent")
    return result


def linear(rows, x):
    if x <= rows[0][0]:
        return rows[0][1]
    if x >= rows[-1][0]:
        return rows[-1][1]
    n = bisect_right(rows, x, key=lambda row: row[0])
    a, av = rows[n - 1]
    b, bv = rows[n]
    u = f32(f32(x - a) / f32(b - a))
    return f32(av + f32(u * f32(bv - av)))


def shift(curves, tick):
    # 138 BPM / 48 kHz -> an original 16:16 beat counter. Register 15 is
    # the outer frame beat; event 36's register 0 is its own [0,1] phase.
    q = (START + tick) * 5888 // 1875
    beat = f32(q / 65536)
    phase = min(1., (q - 320 * 65536) / (32 * 65536))
    echo, stomp = curves["echo2"], curves["stompecho"]
    even = linear(echo, (beat * .5) % 1)
    odd = f32(linear(echo, f32(f32(beat * .5) + .5) % 1) * f32(.3))
    swell = f32(f32(8 * linear(stomp, (beat * .125) % 1)) * phase)
    return f32(even + f32(odd + swell)) / 16


def knots(source, base):
    ticks = {key["tick"] for key in base["keys"]}
    # Include the nearest presentation tick for each knot and 2/8-beat wrap.
    # Refine the non-affine product between knots; do not undersample the
    # narrow stomp pulse just because the old position track is coarser.
    for name, period, offsets in (("echo2", 2, (0, .5)), ("stompecho", 8, (0,))):
        for whole in range(320 // period - 1, 352 // period + 2):
            for phase in (0., *(pt for pt, _ in source[name]), 1.):
                for offset in offsets:
                    at = (whole + phase - offset) * period * 480000 / 23 - START
                    t = round(at)
                    if 0 <= t <= END:
                        ticks.add(t)
    at = lru_cache(None)(lambda t: shift(source, t))
    def refine(a, b):
        if b - a < 3:
            return
        m = (a + b) // 2
        if abs(at(m) - (at(a) + (at(b) - at(a)) * ((m-a)/(b-a)))) > 1 / 8192:
            ticks.add(m)
            refine(a, m)
            refine(m, b)
    ordered = sorted(ticks)
    for a, b in zip(ordered, ordered[1:]):
        refine(a, b)
    return sorted(ticks)


def scene(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    ix, = (i for i, line in enumerate(lines) if line.startswith("  param scene "))
    return lines, ix, json.loads(shlex.split(lines[ix])[2])


def presentation(project):
    """The selected 16:9 monitor configuration; not an archival setting claim."""
    raw = Path(project).read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("expected the pinned Theta final 1.01 project")
    size, flags = struct.unpack_from("<2I", raw, 123116)
    center_x, center_y, zoom_x, zoom_y = struct.unpack_from("<4f", raw, 123116 + 11*4)
    if (size, flags, center_x, center_y) != (3, 3, 0., 0.) or zoom_x != zoom_y:
        raise ValueError("unexpected direct viewport 980")
    # The demo's 2:1 viewport occupies 8/9 of a 16:9 frame's height.
    # Correct the ordinary camera's angular slopes; no ray-origin/roll change.
    ratio, height = 16/9, 8/9
    fov = math.degrees(2*math.atan(1/(zoom_y*2*height)))
    material = struct.unpack_from("<64I", raw, 64492)
    if (material[0], material[1], material[9], material[28], material[48] & 0x1e) != (
            0x6000, 0, 0x10, 0xffffffff, 0):
        raise ValueError("wrong subtract-band blend/light/combiner/color/pass")
    def band(tag, top, bottom, code):
        return dict(blend=tag, rect_q16=[0,round(top*65536),65536,round(bottom*65536)],
                    base_rgb_q16=[code]*3, offset_q16=[0]*3)
    top = (1-height)/2
    rows = []
    for pos in (67844, 67728):  # root 532 submits bottom 528, then top 527
        size, x0, y0, x1, y1 = struct.unpack_from("<I4f", raw, pos)
        if (size, x0, x1, raw[pos+40:pos+44]) != (4, 0., 1., bytes(4)):
            raise ValueError("unexpected source subtract rectangle")
        rows.append(band("subtract",top+height*y0,top+height*y1,255*256))
    # PaintHole writes black outside the master viewport AFTER the root.
    rows += [band("multiply",0,top,0), band("multiply",1-top,1,0)]
    return ratio, fov, rows


def author(project):
    source = curves(project)
    _, _, original = scene(BASE)
    lines, ix, result = scene(HERE / "generation9.nwgraph")
    base = original["cameras"][0]["shots"][0]
    shot = result["cameras"][0]["shots"][0]
    controls = source_pose.load(project.read_bytes())
    times = set(knots(source, base["position_track"]))
    shot["position_track"], shot["target_track"] = source_pose.tracks(
        controls, times, START, END, lambda t: shift(source,t))
    shot["position"] = shot["position_track"]["keys"][0]["value"]
    shot["target"] = shot["target_track"]["keys"][0]["value"]
    # The original viewport installs a camera-position default point light
    # when this scene registers no lights (genoverlay.cpp, Exec_IPP_Viewport).
    result["lights"] = [dict(id="viewport_headlight", type="point", color=[f32(120/255)]*3,
                             intensity=1, range=2, position=shot["position"],
                             position_track=shot["position_track"])]
    aspect, fov, bands = presentation(project)
    shot["projection"].update(aspect=aspect, fov_degrees=fov)
    # Start with the unmodified stock fades; make regeneration idempotent.
    stock_line, = (l for l in BASE.read_text(encoding="utf-8").splitlines()
                   if l.startswith("  param production "))
    production = json.loads(shlex.split(stock_line)[2])
    production["screen_layers"]["version"] = 2
    production["screen_layers"]["layers"].extend(bands)
    ip, = (i for i,l in enumerate(lines) if l.startswith("  param production "))
    lines[ip] = "  param production " + json.dumps(json.dumps(production, sort_keys=True, separators=(",", ":")))
    lines[ix] = "  param scene " + json.dumps(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return "\n".join(lines) + "\n"

def check_all_ticks(project, graph):
    """Independent original Hermite basis vs binary32-staged editable keys."""
    source = curves(project)
    controls = source_pose.load(project.read_bytes())
    def hermite(c):
        rows = c.keys
        times = tuple(p for p,_ in rows)
        def at(p):
            if p <= times[0]: return rows[0][1]
            if p >= times[-1]: return rows[-1][1]
            i = bisect_right(times,p)-1
            a,x = rows[i]; b,y = rows[i+1]; u=(p-a)/(b-a)
            before, after = rows[max(0,i-1)], rows[min(i+2,len(rows)-1)]
            m0=(b-a)*(y-before[1])/(b-before[0]); m1=(b-a)*(after[1]-x)/(after[0]-a)
            return ((2*u**3-3*u*u+1)*x + (u**3-2*u*u+u)*m0
                    + (-2*u**3+3*u*u)*y + (u**3-u*u)*m1)
        return at
    axes = [hermite(c) for c in controls[:5]]  # roll is identically zero
    shot = scene(graph)[2]["cameras"][0]["shots"][0]
    def sample(rows):
        for a,b in zip(rows, rows[1:]):
            n=b["tick"]-a["tick"]; v=list(map(f32,a["value"]))
            slopes=tuple(f32(f32(y)-x) for x,y in zip(v,b["value"],strict=True))
            for k in range(n):
                u=f32(k/n)
                yield tuple(f32(x+f32(u*dy)) for x,dy in zip(v,slopes,strict=True))
        yield tuple(map(f32,rows[-1]["value"]))
    e,aim = (shot[k]["keys"] for k in ("position_track","target_track"))
    lifts = [{"tick":r["tick"],"value":[shift(source,r["tick"])]} for r in e]
    worst_eye=worst_angle=worst_lift=0.; count=0
    for t,(eye,target,(lift,)) in enumerate(zip(sample(e),sample(aim),sample(lifts),strict=True)):
        p=source_pose.phase(t,START)
        x,y,z,pitch,yaw = (axis(p) for axis in axes)
        a,b = math.tau*pitch,math.tau*yaw
        direction=(-math.cos(a)*math.sin(b),-math.sin(a),math.cos(a)*math.cos(b))
        expected_lift=shift(source,t)
        worst_eye=max(worst_eye,math.dist(eye,(-x/16,y/16+expected_lift,z/16)))
        worst_angle=max(worst_angle,source_pose.angle(direction,tuple(b-a for a,b in zip(eye,target,strict=True))))
        worst_lift=max(worst_lift,abs(lift-expected_lift)); count+=1
    if (count != END+1 or worst_eye >= source_pose.POSITION_LIMIT
            or worst_angle >= source_pose.ANGLE_LIMIT or worst_lift >= .00026):
        raise ValueError(f"direct-view residual: {count} ticks; {worst_eye}, {worst_angle}, {worst_lift}")
    return dict(local_tick_count=count, keys=len(e), max_eye_world=worst_eye,
                max_direction_degrees=math.degrees(worst_angle), max_isolated_lift_world=worst_lift)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path, help="new editable graph, or an existing graph with --check")
    parser.add_argument("--check", action="store_true", help="compare cubic pose and isolated lift at every local tick")
    args = parser.parse_args()
    if args.check:
        print(json.dumps(check_all_ticks(args.project, args.output), indent=2))
        raise SystemExit(0)
    content = author(args.project)
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        out.write(content)
