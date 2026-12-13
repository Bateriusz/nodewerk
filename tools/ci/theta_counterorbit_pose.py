"""Independent Counterorbit checks of the pinned project records and actual NFS1 pose keys."""

from bisect import bisect_right
from fractions import Fraction
from hashlib import sha256
from itertools import product
import math
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import film_scene_table as nfs


ORIGINAL = ROOT / "references/farbrausch/fr_public/werkkzeug3/data/theta/theta_final.k"
ORIGINAL_SHA = "abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48"
EVENT = (238588, 238700, "118e56974c1a9afc2d877cd5e14458ebfbabacf1666dbf92441917057e87066c")
CUBE = (10896, 11004, "15ed11955ef23d561c57dd380bc22265113e87bd992b76ddfd2885bf4c613a04")
TRANSLATE = (71344, 71440, "b02f2881a69e25ff1912b387965a7be84db767a8e7035bf3f39e451433c623be")
REPEAT = (72024, 72148, "9edf6321fe4ca25699faffae62b0763e46a08e238e45a533adebf6eff35c2d52")
AUXILIARY = (72900, 73516, "f0b36ed95356cbd77c9d7a7eb89a59f7961f28b737494570608d49cfb0fb8c07")
COMMON = (73768, 74356, "cdfd00c5442d91a7642c8bcd808e6c4dfd551c1c87a0d9ddb4f3cb0ff5633c53")
CURVES = {
    "basspound2": (250448, 250664, "ef5aaad588d47ac07808adb0cc55a66646cf3086d1607634ce6c0137aa41d2c2"),
    "roundabout": (250664, 250784, "5f237ccbedbc84038b8ac4523d0a96cee14c217eaa4378878ad39c1527d704df"),
    "poundecho": (250784, 250984, "947700a255a75e45f4c3d8a9d187cc03005f9b3a89157852d7b03b876543f038"),
}
DURATION = 333913
WRAPS = (41739, 83478, 125217, 166956, 208695, 250434, 292174)
LIMITS = (.00035, .00125, .0004375)
CORNERS_XZ = tuple(product((-.5, .5), repeat=2))
F32 = struct.Struct("<f")


def need(condition, reason):
    if not condition:
        raise ValueError("Counterorbit pose: " + reason)


def f32(value):
    return F32.unpack(F32.pack(value))[0]


def span(raw, record):
    start, end, expected = record
    observed = raw[start:end]
    need(sha256(observed).hexdigest() == expected, "pinned project record differs")
    return observed


def words(raw):
    return tuple(value for value, in struct.iter_unpack("<I", raw))


def curve_words(raw, name):
    index, channels, interpolation, reserved, label_bytes = struct.unpack_from("<5I", raw)
    need(channels == 3 and interpolation == 1 and reserved == 0 and index in (0, 2)
         and raw[20:20 + label_bytes] == name.encode("ascii"), "source curve header differs")
    cursor = 20 + (label_bytes + 3) // 4 * 4
    curves = []
    for channel in range(channels):
        count, reserved = struct.unpack_from("<2I", raw, cursor)
        need(0 < count <= 8 and reserved == 0, "source curve channel differs")
        cursor += 8
        end = cursor + count * 8
        if channel == 1:
            curves = tuple(struct.iter_unpack("<2f", raw[cursor:end]))
        cursor = end
    need(cursor == len(raw) and all(a[0] < b[0] for a, b in zip(curves, curves[1:])), "source curve inventory differs")
    return curves


def source_motion(path):
    raw = path.read_bytes()
    need(len(raw) == 1276504 and sha256(raw).hexdigest() == ORIGINAL_SHA, "original project bytes differ")
    event = span(raw, EVENT)
    need(words(event[:16]) == (591, 48 << 16, 64 << 16, 0) and b"generation2" in event, "wrong original event")
    cube = words(span(raw, CUBE))
    translation = words(span(raw, TRANSLATE))
    repeat = words(span(raw, REPEAT))
    need(cube[0] == 0x81 and cube[14:21] == (1, 1, 1, 15, 0x3f800000, 0x3f800000, 0x3f800000),
         "wrong bottom-origin unit cube")
    need(translation[0] == 0x88 and translation[-9:] == (0x3f800000,) * 3 + (0,) * 3 + (0x40940000, 0, 0)
         and repeat[0] == 0x95 and repeat[14:24] == (0x3f800000,) * 3 + (0, 0x3e29fbe7, 0, 0, 0, 0, 6),
         "wrong translation or six-copy matrix step")
    aux, common = span(raw, AUXILIARY), span(raw, COMMON)
    need(b"roundabout" in aux and b"basspound2" in aux and common.count(b"poundecho") == 2,
         "wrong source branch motion programs")
    radius, = F32.unpack(struct.pack("<I", translation[-3]))
    step, = F32.unpack(struct.pack("<I", repeat[18]))
    curves = {name: curve_words(span(raw, record), name) for name, record in CURVES.items()}
    need(curves["roundabout"][-1] == (1., step), "rotation and placement step disagree")
    return radius, step, curves


def first_reaching(phase):
    q = math.ceil(phase * (1 << 20))
    return math.ceil(Fraction((q - 2) * 1875 - 1370, 5888))


def expected_keys(curves):
    """Independent rational clock inversion for authored knot ticks."""
    rotation, position = {0, DURATION - 1}, {0, DURATION - 1}
    terms = [(curves["roundabout"], 0, True), (curves["basspound2"], 0, False),
             (curves["poundecho"], 0, False), (curves["poundecho"], Fraction(1, 2), False)]
    for points, half, angles in terms:
        for cycle in range(9):
            previous = None
            for when, value in points:
                boundary = (cycle + Fraction(when) - half) / 8
                tick = first_reaching(boundary)
                if 0 < tick < DURATION:
                    position.update((tick - 1, tick))
                    if angles:
                        rotation.update((tick - 1, tick))
                if angles and previous:
                    start, angle = previous
                    count = max(1, math.ceil(abs(value - angle) * math.tau / .020))
                    for segment in range(1, count):
                        knot = (boundary - start) * Fraction(segment, count) + start
                        tick = first_reaching(knot)
                        if 0 < tick < DURATION:
                            position.add(tick)
                previous = boundary, value
    return tuple(sorted(position)), tuple(sorted(rotation))


def scene_table(raw):
    header = nfs.HEADER.unpack_from(raw)
    need(nfs.validate(raw) and header[:3] == (0x3153464e, 1, 15) and header[6] == 4473,
         "unexpected actual NFS1 scene/key inventory")
    rows = tuple(nfs.OBJECT.unpack_from(raw, header[7] + i * nfs.OBJECT.size) for i in range(15))
    keys = tuple(nfs.KEY.unpack_from(raw, header[11] + i * nfs.KEY.size) for i in range(header[6]))
    return rows, keys


def evaluate_spline(keys, p):
    for (a, av), (b, bv) in zip(keys, keys[1:]):
        if p < b:
            t = f32(f32(p - a) / f32(b - a))
            return f32(av + f32(t * f32(bv - av)))
    return keys[-1][1]


def wire_track(keys):
    """Read the archived linear spans in runtime order, rounded to binary32."""
    for a, b in zip(keys, keys[1:]):
        start, x, y, z, _ = a
        end = b[0]
        dx, dy, dz = f32(b[1] - x), f32(b[2] - y), f32(b[3] - z)
        for tick in range(start, end):
            t = f32((tick - start) / (end - start))
            yield f32(x + f32(t * dx)), f32(y + f32(t * dy)), f32(z + f32(t * dz))
    yield keys[-1][1:4]


def key_sample(keys, tick):
    index = bisect_right(keys, tick, key=lambda row: row[0]) - 1
    a = keys[index]
    if tick == a[0]:
        return a[1:4]
    b = keys[index + 1]
    t = f32((tick - a[0]) / (b[0] - a[0]))
    return tuple(f32(x + f32(t * f32(y - x))) for x, y in zip(a[1:4], b[1:4], strict=True))


def rotate(angle):
    """The source Y matrix acts on x+i*z with this complex multiplier."""
    return complex(math.cos(angle), -math.sin(angle))


def verify_poses(raw, authority, *, check_ticks=None):
    radius, step, curves = authority
    rows, keys = scene_table(raw)
    position_ticks, rotation_ticks = expected_keys(curves)
    need(len(position_ticks) == 696 and len(rotation_ticks) == 48
         and tuple(tick for tick in WRAPS if tick in rotation_ticks and tick - 1 in rotation_ticks) == WRAPS,
         "wrong independent knot inventory")
    tracks = []
    for actor, row in enumerate(rows[9:]):
        p0, npos, r0, nrot, s0, nscale = row[12:18]
        pos, rot = keys[p0:p0 + npos], keys[r0:r0 + nrot]
        need(row[0] == nfs.NONE and row[9:12] == (1., 1., 1.) and (s0, nscale) == (0, 0)
             and tuple(k[0] for k in pos) == position_ticks and tuple(k[0] for k in rot) == rotation_ticks
             and all(k[4] == 0 for k in (*pos, *rot)), f"outer_{actor} wrong slot, track modes or exact key times")
        tracks.append((pos, rot))

    maxima = [[0., 0., 0.] for _ in tracks]
    repeat = rotate(step * math.tau)
    copies = [1 + 0j]
    for _ in range(5):
        copies.append(copies[-1] * repeat)
    wrap_previous = {}
    observed_wraps = []
    boundary_ticks = {*WRAPS, *(tick - 1 for tick in WRAPS)}
    highest_seam = 0.
    old_period = 0
    checks = 0
    selected = range(DURATION) if check_ticks is None else sorted(check_ticks)
    samples = [(wire_track(pos), wire_track(rot)) for pos, rot in tracks] if check_ticks is None else None
    for tick in selected:
        q = (5888 * tick + 1370) // 1875 + 2
        period, inner = divmod(q, 1 << 17)
        if period != old_period:
            observed_wraps.append(tick)
            old_period = period
        poses = (tuple((next(position), next(rotation)) for position, rotation in samples) if samples is not None else
                 tuple((key_sample(position, tick), key_sample(rotation, tick)) for position, rotation in tracks))
        checks += 1
        phase = inner / (1 << 17)
        spin = evaluate_spline(curves["roundabout"], phase)
        pulse = evaluate_spline(curves["basspound2"], phase)
        echo = evaluate_spline(curves["poundecho"], phase)
        half = evaluate_spline(curves["poundecho"], (phase + .5) % 1.)
        lift = f32(pulse + f32(-echo - f32(f32(.3) * half)))
        event_matrix = rotate(spin * math.tau)
        for actor, ((x, y, z), (pitch, yaw, roll)) in enumerate(poses):
            slot = (period + actor) % 6
            turns = slot * step + spin
            if tick in boundary_ticks:
                # The five almost-continuous placements can satisfy distance
                # tolerances on the wrong side of a reset. Authenticate their
                # serialized knot values before applying any geometric limit.
                angle = turns * math.tau
                wire_boundary = tuple(f32(round(x, 7)) for x in (
                    radius * math.cos(angle), .5 + lift, -radius * math.sin(angle), 360 * turns))
                need((x, y, z, yaw) == wire_boundary, f"outer_{actor} wrong exact wrap side at {tick}")
            source_axes = event_matrix * copies[slot]
            source_center = source_axes * radius
            got_axes = rotate(math.radians(yaw))
            delta = complex(x, z) - source_center
            dy = y - (.5 + lift)
            center = math.hypot(abs(delta), dy)
            angle = abs(yaw - turns * 360.)
            # Converting bottom- to center-origin adds +0.5 to the source Y.
            # Top and bottom corners have the same residual for a rigid Y turn.
            axes_delta = got_axes - source_axes
            corner = max(math.hypot(abs(delta + axes_delta * complex(cx, cz)), dy) for cx, cz in CORNERS_XZ)
            errors = center, angle, corner
            need(pitch == roll == 0 and all(a <= b for a, b in zip(errors, LIMITS, strict=True)),
                 f"outer_{actor} wrong source pose at {tick}: center={center} yaw={angle} corner={corner}")
            maxima[actor] = [max(a, b) for a, b in zip(maxima[actor], errors, strict=True)]
            if tick + 1 in WRAPS:
                wrap_previous[actor] = complex(x, z)
            if tick in WRAPS and actor in wrap_previous:
                highest_seam = max(highest_seam, abs(complex(x, z) - wrap_previous[actor]))
    if check_ticks is None:
        need(tuple(observed_wraps) == WRAPS, "wrong independent phase reset ticks")
        need(.115 < highest_seam < .118, "original placement seam disappeared or moved")
    return {"actor_tick_checks": checks * len(tracks), "corner_checks": checks * len(tracks) * 8,
            "maxima": maxima, "wraps": observed_wraps, "max_seam": highest_seam}


def read_model_pose(model):
    table, = (p.value for p in model.parameters if p.type == "film_scene_v1"
              and nfs.HEADER.unpack_from(p.value)[2] == 15 and nfs.HEADER.unpack_from(p.value)[6] == 4473)
    return table


def protected_rows(raw, stock):
    rows, _ = scene_table(raw)
    h = nfs.HEADER.unpack_from(stock)
    need(h[2] == 15, "unexpected stock actor inventory")
    before = tuple(nfs.OBJECT.unpack_from(stock, h[7] + i * nfs.OBJECT.size) for i in range(15))
    need(rows[:9] == before[:9] and all(a[:12] == b[:12] for a, b in zip(rows[9:], before[9:], strict=True)),
         "protected actor geometry, material, transform or tracks changed")
    candidate = nfs.HEADER.unpack_from(raw)
    need(raw[candidate[8]:candidate[10]] == stock[h[8]:h[10]], "protected object fields or materials changed")
    # Track offsets may move with the additional keys. Compare those tracks by
    # span and absolute key bytes separately from the changed swept bounds.
    common = candidate[11], h[11]
    for row in before[:9]:
        for first, count in zip(row[12:18:2], row[13:18:2], strict=True):
            a, b = (offset + first * nfs.KEY.size for offset in common)
            size = count * nfs.KEY.size
            need(raw[a:a + size] == stock[b:b + size], "protected actor key bytes changed")


def negative_controls(raw, stock, authority):
    rows, keys = scene_table(raw)
    header = nfs.HEADER.unpack_from(raw)
    radius, step, curves = authority
    actor = 2
    start, count, rotations, rotation_count = rows[9 + actor][12:16]
    pos = {k[0]: (i, k) for i, k in enumerate(keys[start:start + count], start)}
    rot = {k[0]: (i, k) for i, k in enumerate(keys[rotations:rotations + rotation_count], rotations)}
    wrap_tick = WRAPS[2]
    probe = first_reaching(Fraction(3, 512))
    echo_probe = first_reaching(Fraction(35, 512))
    need(all(t in pos for t in (wrap_tick - 1, wrap_tick, probe, echo_probe)), "negative controls lack prescribed keys")

    def replace_key(index, row):
        altered = bytearray(raw)
        nfs.KEY.pack_into(altered, header[11] + index * nfs.KEY.size, *row)
        return altered

    def lifted(tick, delta):
        index, (t, x, y, z, mode) = pos[tick]
        return replace_key(index, (t, x, y + delta, z, mode))

    def phase(tick):
        return (((5888 * tick + 1370) // 1875 + 2) % (1 << 17)) / (1 << 17)

    p = phase(probe)
    common = -evaluate_spline(curves["poundecho"], p) - .3 * evaluate_spline(curves["poundecho"], (p + .5) % 1.)
    missing_half = .3 * evaluate_spline(curves["poundecho"], (phase(echo_probe) + .5) % 1.)
    i, (t, x, y, z, mode) = rot[wrap_tick]
    reverse = replace_key(i, (t, x, -y, z, mode))
    j, (_, _, ground, _, mode) = pos[wrap_tick]
    angle = (actor + 3) * math.tau / 6
    exact_sixth = replace_key(j, (t, radius * math.cos(angle), ground, -radius * math.sin(angle), mode))
    fixed = rotate((actor * step + evaluate_spline(curves["roundabout"], phase(wrap_tick))) * math.tau) * radius
    fixed_color = replace_key(j, (t, fixed.real, ground, fixed.imag, mode))
    hold = replace_key(j, (t, *pos[wrap_tick - 1][1][1:]))
    shift = replace_key(i, (t + 1, *rot[t][1][1:]))
    variants = {
        "reversed-yaw": (reverse, wrap_tick), "wrong-pivot": (lifted(probe, -.5), probe),
        "exact-sixth": (exact_sixth, wrap_tick), "omitted-common": (lifted(probe, -common), probe),
        "doubled-common": (lifted(probe, common), probe), "missing-half-echo": (lifted(echo_probe, missing_half), echo_probe),
        "one-tick-reset": (shift, wrap_tick), "wrong-side-hold": (hold, wrap_tick), "fixed-color-slot": (fixed_color, wrap_tick),
    }
    checked = []
    for name, (variant, tick) in variants.items():
        try:
            verify_poses(variant, authority, check_ticks={tick})
        except ValueError as error:
            expected = ("exact key times" if name == "one-tick-reset" else
                        "wrong exact wrap side" if tick == wrap_tick else "wrong source pose")
            need(expected in str(error), f"{name} rejected for another reason: {error}")
            checked.append(name)
        else:
            raise ValueError(f"Counterorbit pose donor {name} passed")
    damaged = bytearray(raw)
    address = header[7] + 8 * nfs.OBJECT.size + 8
    struct.pack_into("<I", damaged, address, (rows[8][2] + 1) % header[4])
    try:
        protected_rows(damaged, stock)
    except ValueError as error:
        need("protected actor" in str(error), f"ninth actor donor rejected for another reason: {error}")
        checked.append("ninth-actor")
    else:
        raise ValueError("Counterorbit ninth actor donor passed")
    return checked
