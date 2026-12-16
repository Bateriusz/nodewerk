"""Occurrence-local additive rigid transforms for indexed raster sources."""

from dataclasses import dataclass
from math import gcd

import nw06_raster_projection as projection

Q = projection.Q
CHANNELS = {
    "transform.position": ("translation", 64),
    "transform.rotation": ("rotation_turns", 16),
}


@dataclass(frozen=True)
class Term:
    channel: str
    start: tuple[int, int, int]
    end: tuple[int, int, int]


@dataclass(frozen=True)
class Affine:
    clock: projection.Clock
    windows: tuple[projection.Window, ...]
    stages: tuple[dict, ...]

    def phase(self, tick):
        n, d, s = self.clock.numerator, self.clock.denominator, self.clock.samples_per_beat
        for row in self.windows:
            if row.local_begin <= tick < row.local_end:
                master = row.master_begin + tick - row.local_begin
                beat = (master * n // d) * Q // s
                return (beat - row.cut_begin_q16) * Q // (row.cut_end_q16 - row.cut_begin_q16)
        return None

    def evaluate(self, tick):
        phase = self.phase(tick)
        rows = []
        for stage in self.stages:
            row = {key: stage[key] for key in ("scale", "rotation_turns", "translation")}
            if phase is not None:
                for term in stage["tracks"]:
                    field, _ = CHANNELS[term.channel]
                    row[field] = tuple(base + interpolate(a, b, phase) / Q for base, a, b in
                                       zip(row[field], term.start, term.end, strict=True))
            rows.append(row)
        return tuple(rows)


def interpolate(start, end, phase):
    """Round the signed result to nearest even without float arithmetic."""
    quotient, remainder = divmod(start * Q + (end - start) * phase, Q)
    return quotient + (remainder > Q // 2 or (remainder == Q // 2 and quotient % 2 == 1))


def read(raw, duration, label):
    from nw06_raster import fail, f32, integer, object_exact, vector

    object_exact(raw, ("version", "clock", "windows", "stages"), label)
    integer(raw["version"], 3, 3, label + ".version")
    if type(raw["windows"]) is not list or not 1 <= len(raw["windows"]) <= 3:
        fail(label, "expected one to three occurrence windows")
    clock, windows = projection.read_windows(raw["clock"], raw["windows"], duration, label)
    if type(raw["stages"]) is not list or not 1 <= len(raw["stages"]) <= 3:
        fail(label, "expected one to three SRT stages")
    stages = []
    for i, stage in enumerate(raw["stages"]):
        at = f"{label}.stages[{i}]"
        object_exact(stage, ("scale", "rotation_turns", "translation", "tracks"), at)
        clean = {
            "scale": vector(stage["scale"], 3, .125, 32, at + ".scale"),
            "rotation_turns": vector(stage["rotation_turns"], 3, -16, 16, at + ".rotation_turns"),
            "translation": vector(stage["translation"], 3, -64, 64, at + ".translation"),
        }
        if type(stage["tracks"]) is not list or len(stage["tracks"]) > len(CHANNELS):
            fail(at, "expected at most one position and one rotation track")
        terms = {}
        for track in stage["tracks"]:
            object_exact(track, ("channel", "start_q16", "end_q16"), at + ".track")
            channel = track["channel"]
            if type(channel) is not str or channel not in CHANNELS or channel in terms:
                fail(at, "unexpected or repeated track channel")
            start, end = (vector(track[k], 3, -4 * Q, 4 * Q, at + "." + k, True)
                          for k in ("start_q16", "end_q16"))
            field, bound = CHANNELS[channel]
            for endpoint in (start, end):
                for base, offset in zip(clean[field], endpoint, strict=True):
                    value = base + offset / Q
                    if abs(value) > bound:
                        fail(at, f"tracked {field} exceeds its admitted range")
                    f32(value, -bound, bound, at + "." + field)
            terms[channel] = Term(channel, start, end)
        stages.append({**clean, "tracks": tuple(terms.values())})
    return Affine(clock, windows, tuple(stages))


def phase_hlsl(clock, windows, name):
    n, d, s = clock.numerator, clock.denominator, clock.samples_per_beat
    arms = []
    for row in windows:
        width = row.cut_end_q16 - row.cut_begin_q16
        divisor = gcd(width, Q)
        arms.append(f"""    if(tick>={row.local_begin}u && tick<{row.local_end}u){{
        uint master={row.master_begin}u+(tick-{row.local_begin}u);
        uint sample=(master/{d}u)*{n}u+((master%{d}u)*{n}u)/{d}u;
        uint beat=(sample/{s}u)*65536u+((sample%{s}u)*65536u)/{s}u;
        return ((beat-{row.cut_begin_q16}u)*{Q//divisor}u)/{width//divisor}u;
    }}""")
    return f"uint {name}(uint tick){{\n" + "\n".join(arms) + "\n    return 65536u;\n}\n"


def hlsl(affine):
    return """int AffineInterpolateQ16(int start,int end,uint phase){
    int delta=end-start;
    uint distance=uint(abs(delta));
    uint low=phase*(distance&65535u);
    uint magnitude=phase*(distance>>16u)+(low>>16u);
    int sign=delta<0?-1:1;
    int value=start+sign*int(magnitude);
    uint remainder=low&65535u;
    if(remainder>32768u||(remainder==32768u&&(value&1)!=0))value+=sign;
    return value;
}
""" + phase_hlsl(affine.clock, affine.windows, "AffinePhaseQ16")
