"""Finite 48 kHz presentation to 44.1 kHz source-sample phase (CPU only)."""
from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache

from film_wire_numeric import fp32

KEY = "source_sample_phase"
U32 = (1 << 32) - 1
TICKS_MAX = 1 << 24


def fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def _sample(tick):
    whole, remainder = divmod(tick, 160)
    return whole * 147 + remainder * 147 // 160


def _ceiling_sample(sample):
    return -(-(sample * 160) // 147)


@dataclass(frozen=True)
class SourceSamplePhase:
    begin: int
    end: int
    samples_per_beat: int
    anchor: int
    span: int
    crop: tuple[float, float]

    @property
    def duration(self):
        return self.end - self.begin

    def check_tick(self, tick):
        if type(tick) is not int or not 0 <= tick < self.duration:
            fail("playback requires a half-open local integer tick")
        return tick

    def delta(self, tick):
        sample = _sample(self.begin + self.check_tick(tick))
        whole, remainder = divmod(sample, self.samples_per_beat)
        q = (whole << 16) + ((remainder << 16) // self.samples_per_beat)
        delta = q - self.anchor
        if not 0 <= delta < self.span:
            fail("source sample fell outside the admitted beat window")
        return delta

    def phase_for_delta(self, delta):
        # The admitted beat denominator is a power of two and all integer
        # operands are exactly representable. `span` itself is inspection only.
        if type(delta) is not int or not 0 <= delta <= self.span:
            fail("source delta is outside its finite beat domain")
        lo, hi = self.crop
        return fp32(lo + fp32(fp32(hi-lo) * fp32(delta/self.span)))

    @lru_cache(maxsize=8, typed=True)
    def sample(self, tick):
        delta = self.delta(tick)
        return delta, self.phase_for_delta(delta)

    def phase(self, tick):
        return self.sample(tick)[1]

    def thresholds(self, keys):
        # `span+1` is deliberately allowed as the first unreachable threshold.
        values = range(self.span+1)
        return tuple(bisect_left(values, key, key=self.phase_for_delta) for key in keys)


def admit(settings, duration):
    raw = settings.get(KEY)
    if type(raw) is not dict or set(raw) != {"version", "absolute", "beat_window", "samples_per_beat", "crop"}:
        fail("expected the closed source-sample phase declaration")
    a, w, crop, spb = (raw[name] for name in ("absolute", "beat_window", "crop", "samples_per_beat"))
    if (type(raw["version"]) is not int or raw["version"] != 1 or
            type(a) is not list or len(a) != 2 or any(type(x) is not int for x in a) or
            type(w) is not list or len(w) != 2 or any(type(x) is not int for x in w) or
            type(spb) is not int or not 1 <= spb <= 65535 or
            type(crop) is not list or len(crop) != 2 or
            any(type(x) not in (int,float) or not 0 <= x <= 1 for x in crop)):
        fail("invalid bounded clock and crop fields")
    anchor_beat, past_beat = w
    span_beats = past_beat - anchor_beat
    lo, hi = map(fp32, crop)
    if (not 0 <= anchor_beat < past_beat <= 65535 or not 1 <= span_beats <= 256 or
            span_beats & (span_beats-1) or not lo < hi or not crop[0] < crop[1]):
        fail("require a finite increasing crop on an exact integer phase denominator")
    expected = [_ceiling_sample(beat * spb) for beat in w]
    if (a != expected or not 0 <= a[0] < a[1] <= U32 or
            type(duration) is not int or not 0 < duration <= TICKS_MAX or a[1]-a[0] != duration):
        fail("absolute cue must match the admitted half-open source clock")
    clock = SourceSamplePhase(*a, spb, anchor_beat << 16, span_beats << 16, (lo,hi))
    clock.delta(0)
    clock.delta(duration-1)
    return clock
