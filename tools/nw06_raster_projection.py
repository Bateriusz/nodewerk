"""Source-authored rational-clock, signed Q16 material translation.

Only admitted uint32 arithmetic reaches the stateless raster vertex shader.
The track owns material coordinates; it does not change the Player's clock.
"""

from dataclasses import dataclass
from math import gcd

FIELD = "projection_translation_track"
Q = 1 << 16
UINT_MAX = (1 << 32) - 1


@dataclass(frozen=True)
class Clock:
    numerator: int
    denominator: int
    samples_per_beat: int


@dataclass(frozen=True)
class Window:
    local_begin: int
    local_end: int
    master_begin: int
    cut_begin_q16: int
    cut_end_q16: int


@dataclass(frozen=True)
class Track:
    clock: Clock
    start_q16: int
    end_q16: int
    windows: tuple[Window, ...]


def _first_master(beat_q16, clock):
    sample = (beat_q16 * clock.samples_per_beat + Q - 1) // Q
    return (sample * clock.denominator + clock.numerator - 1) // clock.numerator


def read_track(raw, duration, label):
    def check(ok, reason):
        if not ok:
            raise ValueError(f"raster {label}: {reason}")

    check(type(raw) is dict and set(raw) == {
              "version", "pass", "stage", "clock", "start_q16", "end_q16", "windows"}
          and all(type(raw[key]) is int for key in ("version", "pass", "stage"))
          and (raw["version"], raw["pass"], raw["stage"]) == (2, 1, 0),
          "expected v2 projection pass 1, stage 0 descriptor")
    check(all(type(raw[key]) is int and -4 * Q <= raw[key] <= 4 * Q
              for key in ("start_q16", "end_q16")),
          "expected signed Q16 endpoints in [-262144,262144]")
    clock, tracked = read_windows(raw["clock"], raw["windows"], duration, label)
    # abs(delta) <= 8*Q. Splitting before multiplication bounds the low
    # product by (Q-1)^2 < UINT_MAX and the integral by 8*Q. Adding the
    # signed integral stays between the admitted endpoints; rounding adds
    # at most one toward the other endpoint and remains int32-representable.
    return Track(clock, raw["start_q16"], raw["end_q16"], tracked)


def read_windows(raw_clock, rows, duration, label):
    """Admit the rational clock and its exact original half-open cuts."""
    def check(ok, reason):
        if not ok:
            raise ValueError(f"raster {label}: {reason}")

    clock_fields = tuple(Clock.__dataclass_fields__)
    check(type(raw_clock) is dict and set(raw_clock) == set(clock_fields)
          and all(type(raw_clock[key]) is int and 1 <= raw_clock[key] <= 65535
                  for key in clock_fields), "expected clock integers in [1,65535]")
    clock = Clock(**raw_clock)
    n, d, s = (getattr(clock, key) for key in clock_fields)
    check(gcd(n, d) == 1, "source-clock ratio must be reduced")
    check(type(rows) is list and bool(rows), "expected nonempty projection windows")
    tracked = []
    previous = 0
    fields = tuple(Window.__dataclass_fields__)
    for row in rows:
        check(type(row) is dict and set(row) == set(fields)
              and all(type(row[key]) is int and 0 <= row[key] <= UINT_MAX for key in fields),
              "expected unsigned integer window and source-cut fields")
        window = Window(**row)
        start, end, anchor, lo, hi = (getattr(window, key) for key in fields)
        check(previous <= start < end <= duration, "projection windows must be ordered, disjoint and within duration")
        width = hi - lo
        check(width > 0, "cut width must be positive")
        # Guard subtraction first. The exclusive end is checked too, so no
        # intermediate master addition can wrap at the final visible tick.
        right = anchor + (end - start)
        check(right <= UINT_MAX, "projection master clock exceeds uint32")
        check(anchor == _first_master(lo, clock) and right == _first_master(hi, clock),
              "window does not match the original half-open cut")
        # Each quotient product, remainder product and sum has an explicit
        # host-integer bound. Remainder bounds cover the whole interval,
        # including values before the maximum tick's own remainder.
        last = right - 1
        sample_whole = last // d * n
        check(sample_whole <= UINT_MAX and (d - 1) * n <= UINT_MAX,
              "projection sample product exceeds uint32")
        sample = sample_whole + (last % d * n) // d
        check(sample <= UINT_MAX, "projection sample sum exceeds uint32")
        beat_whole = sample // s * Q
        check(beat_whole <= UINT_MAX and (s - 1) * Q <= UINT_MAX,
              "projection beat product exceeds uint32")
        beat = beat_whole + (sample % s * Q) // s
        check(beat <= UINT_MAX, "projection beat sum exceeds uint32")
        first_beat = (anchor * n // d) * Q // s
        check(lo <= first_beat <= beat < hi, "projection phase falls outside its cut")
        factor = Q // gcd(width, Q)
        check((beat - lo) * factor <= UINT_MAX,
              "projection phase numerator exceeds uint32")
        tracked.append(window)
        previous = end
    return clock, tuple(tracked)


def hlsl(track, authored_x):
    n, d, s = (getattr(track.clock, key) for key in Clock.__dataclass_fields__)
    delta = track.end_q16 - track.start_q16
    high, low = divmod(abs(delta), Q)
    sign = "+" if delta >= 0 else "-"
    guards = []
    for row in track.windows:
        start,end,anchor,lo,hi = (
            row.local_begin,row.local_end,row.master_begin,row.cut_begin_q16,row.cut_end_q16)
        divisor = gcd(hi - lo, Q)
        guards.append(f"""    if(effectiveTick>={start}u&&effectiveTick<{end}u){{
        uint master={anchor}u+(effectiveTick-{start}u);
        return ProjectionCutX(master,{lo}u,{Q//divisor}u,{(hi-lo)//divisor}u);
    }}""")
    return f"""float ProjectionCutX(uint master,uint beginQ16,uint phaseMultiply,uint phaseDivide){{
    uint sample=(master/{d}u)*{n}u+((master%{d}u)*{n}u)/{d}u;
    uint beat=(sample/{s}u)*65536u+((sample%{s}u)*65536u)/{s}u;
    uint phase=((beat-beginQ16)*phaseMultiply)/phaseDivide;
    // 0 <= phase < 65536. Split the magnitude before multiplying.
    uint lowProduct=phase*{low}u;
    uint magnitude=phase*{high}u+(lowProduct>>16u);
    uint remainder=lowProduct&65535u;
    int value={track.start_q16}{sign}int(magnitude);
    if(remainder>32768u||(remainder==32768u&&(value&1)!=0))value{sign}=1;
    return float(value)/65536.0;
}}
float ProjectionTranslationX(uint effectiveTick){{
"""+"\n".join(guards)+f"""
    return {authored_x};
}}
"""
