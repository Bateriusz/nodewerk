"""Bounded authored Q16 X projection track, local to the stateless raster VS."""

from dataclasses import dataclass

FIELD = "projection_translation_track"
Q = 1 << 16
UINT_MAX = (1 << 32) - 1
MAX_MASTER = UINT_MAX // 147
SAMPLES_PER_BEAT = 20045
RESET_X = 32750
SLOPE = 100097
END_X = RESET_X - SLOPE


@dataclass(frozen=True)
class Window:
    local_begin: int
    local_end: int
    master_begin: int
    cut_begin_q16: int
    cut_end_q16: int


def _first_master(beat_q16):
    sample = (beat_q16 * SAMPLES_PER_BEAT + Q - 1) // Q
    return (sample * 160 + 146) // 147


def read_track(raw, duration, label):
    def check(ok, reason):
        if not ok:
            raise ValueError(f"raster {label}: {reason}")

    check(type(raw) is dict and set(raw) == {"version", "pass", "stage", "windows"}
          and all(type(raw[key]) is int for key in ("version", "pass", "stage"))
          and (raw["version"], raw["pass"], raw["stage"]) == (1, 1, 0),
          "expected v1 projection pass 1, stage 0 descriptor")
    rows = raw["windows"]
    check(type(rows) is list and 1 <= len(rows) <= 3, "expected one to three projection windows")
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
        check(0 < width <= UINT_MAX // 16 + 1 and width % 4096 == 0,
              "cut width must be a positive multiple of 4096 with bounded phase numerator")
        # The shader only subtracts after the half-open guard. This bound
        # covers both the anchor + offset and the subsequent product by 147.
        right = anchor + (end - start)
        check(right <= MAX_MASTER, "projection master clock exceeds unsigned sample product")
        check(anchor == _first_master(lo) and right == _first_master(hi),
              "window does not match the original half-open cut")
        # The exact first-master equalities mean lo <= beat < hi throughout.
        # Beat reconstruction's quotient product plus remainder is precisely
        # floor(sample * Q / 20045); the remainder product individually fits.
        sample = (right - 1) * 147 // 160
        check(sample * Q // SAMPLES_PER_BEAT <= UINT_MAX
              and (SAMPLES_PER_BEAT - 1) * Q <= UINT_MAX,
              "projection beat clock exceeds unsigned arithmetic")
        tracked.append(window)
        previous = end
    return tuple(tracked)


def hlsl(windows, authored_x):
    guards = []
    for row in windows:
        start,end,anchor,lo,hi = (
            row.local_begin,row.local_end,row.master_begin,row.cut_begin_q16,row.cut_end_q16)
        guards.append(f"""    if(effectiveTick>={start}u&&effectiveTick<{end}u){{
        uint master={anchor}u+(effectiveTick-{start}u);
        return ProjectionCutX(master,{lo}u,{(hi-lo)//4096}u);
    }}""")
    return f"""float ProjectionCutX(uint master,uint beginQ16,uint width4096){{
    uint sample=(master*147u)/160u;
    uint beat=(sample/{SAMPLES_PER_BEAT}u)*65536u+((sample%{SAMPLES_PER_BEAT}u)*65536u)/{SAMPLES_PER_BEAT}u;
    uint phase=((beat-beginQ16)*16u)/width4096;
    // 0 <= phase < 65536. Split the magnitude before multiplying.
    uint low=phase*{SLOPE-Q}u;
    uint magnitude=phase+(low>>16u);
    uint remainder=low&65535u;
    if(remainder>32768u||(remainder==32768u&&(magnitude&1u)!=0u))magnitude+=1u;
    return float({RESET_X}-int(magnitude))/65536.0;
}}
float ProjectionTranslationX(uint effectiveTick){{
"""+"\n".join(guards)+f"""
    return {authored_x};
}}
"""
