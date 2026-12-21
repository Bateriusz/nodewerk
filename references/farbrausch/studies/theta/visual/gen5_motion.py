"""Re-author the original Gen5 whole-lattice Y pulse, not its temporal materials."""

from fractions import Fraction
import hashlib
from pathlib import Path
import struct

START_BEAT, STOP_BEAT = 288, 320
START_TICK, STOP_TICK = ((b * 480000 + 22) // 23 for b in (START_BEAT, STOP_BEAT))
DURATION = STOP_TICK - START_TICK
# One original world unit is 1/16 of a Nodewerk unit here. Bound the sample discrepancy to
# 0.05% of the existing cube half-edge (0.25), not to raster equivalence.
Y_TOLERANCE = 1 / 8192
# echo2's six Y curve records (linear interpolation), as IEEE-754 words.
ECHO_WORDS = (
    (0x00000000, 0x00000000),
    (0x3d400000, 0x3e4390a1),
    (0x3d700000, 0xbb1a8580),
    (0x3dd80000, 0x3da98c83),
    (0x3e480000, 0x00000000),
    (0x3f7f8000, 0x00000000),
)
ECHO = tuple(struct.unpack("<2f", struct.pack("<2I", *row)) for row in ECHO_WORDS)
PROGRAM = (91716, 92332, "4f21badd2893f13bd7aba54ab44ba3a8fc4a6d568cd26b60a03d3214ceab6dbd")
FIELD = {
    "geometry": "lattice", "id": "field", "material": "silver",
    "transform": {"position": [.5, .5, .5], "rotation": [0, 0, 0], "scale": [1, 1, 1]},
}


def check_original(project):
    from source_camera import curves

    # curves() first authenticates the complete final project, including the
    # original curve record and the event/ownership data referenced below.
    echo = curves(project)["echo2"]
    raw = Path(project).read_bytes()
    if struct.unpack_from("<3I", raw, 239032) != (727, START_BEAT << 16, STOP_BEAT << 16):
        raise ValueError("wrong Generation 5 event")
    start, stop, digest = PROGRAM
    if hashlib.sha256(raw[start:stop]).hexdigest() != digest or echo != ECHO:
        raise ValueError("wrong Gen5 transform program or echo2 Y curve")


def position_y(tick):
    from source_camera import f32, linear

    beat = f32(((START_TICK + tick) * 5888 // 1875) / 65536)
    half = f32(beat * .5)
    early = linear(ECHO, half % 1)
    late = f32(linear(ECHO, f32(half + .5) % 1) * f32(.3))
    return .5 - f32(4 * f32(early + late)) / 16


def track():
    # Keep both integer samples around each original knot, or around a
    # beat wrap, in both opposing phases. The reader is otherwise ordinary
    # linear stock position animation, no extra runtime timing dependency.
    points = {0, DURATION}
    phases = {Fraction(x) for x, _ in ECHO}
    for b in range(START_BEAT, STOP_BEAT + 1):
        for p in phases:
            at = Fraction(480000, 23) * (b + 2*p) - START_TICK
            floor = at.numerator // at.denominator
            points.update(t for t in (floor, floor + 1) if 0 <= t <= DURATION)
    return {
        "channel": "transform.position",
        "keys": [dict(tick=t, value=[.5, position_y(t), .5], interpolation="linear") for t in sorted(points)],
    }


def apply(scene):
    if (scene["duration_ticks"] != DURATION or scene["tick_rate_hz"] != 48000 or
            scene["objects"] != [FIELD]):
        raise ValueError("the Generation 5 lattice transform no longer matches the study")
    scene["objects"][0]["tracks"] = [track()]
