"""Packed bank controls and pointwise bounds; no claim about a renderer route."""

from fractions import Fraction
from math import cos, sin, tau
import random

import pytest

from film_camera_bank import (
    BankKey,
    BankTrack,
    CameraBankError,
    HALF_TURN,
    MAX_CAMERA_TICK,
    ORIENTATION_BUDGET_1080P,
    PHASE_MASK,
    PHASE_TURN,
    QUARTER_TURN,
    certify_orientation,
    orientation_error_sq_1080p,
    phase_sin_cos,
    q24,
    segment_step_bounds,
    shortest_delta,
)


def track(*points):
    return BankTrack.from_authored(
        {"keys": [{"tick": tick, "degrees": degrees} for tick, degrees in points]},
        points[0][0],
        points[-1][0],
    )


def test_author_canonicalizes_exact_halfway_signed_zero_and_huge_periodic_aliases():
    degree_per_phase = 360. / PHASE_TURN
    assert q24(0) == q24(-0.) == q24(360 * 10**300) == q24(-360) == 0
    assert q24(degree_per_phase / 2) == 0
    assert q24(1.5 * degree_per_phase) == 2
    assert q24(-1.5 * degree_per_phase) == PHASE_TURN - 2
    assert q24(360. - degree_per_phase / 2) == 0
    assert q24(47 - 360 * 10**300) == q24(47) == q24(407.)
    assert q24(float.fromhex("0x1.fffffffffffffp+1023")) == q24(128)


@pytest.mark.parametrize("degrees", [True, None, "20", float("inf"), -float("inf"), float("nan")])
def test_nonfinite_or_non_numeric_authoring_rejected(degrees):
    with pytest.raises(CameraBankError, match="finite JSON number"):
        q24(degrees)


@pytest.mark.parametrize("before,after,want", [
    (359, 1, 93206), (1, 359, -93206), (-30, 330, 0), (170, -170, 932068),
])
def test_signed_shortest_delta_without_angle_wrapping_artifact(before, after, want):
    assert shortest_delta(q24(before), q24(after)) == want


def test_packed_half_turn_rejected_but_multi_turns_expressed_with_direction_keys():
    quantum = 360. / PHASE_TURN
    with pytest.raises(CameraBankError, match="ambiguous half-turn"):
        track((0, 0), (17, -180))
    with pytest.raises(CameraBankError, match="ambiguous half-turn"):
        track((0, 0), (17, 180. + quantum / 4))
    t = track((0, 0), (20, 120), (40, 240), (60, 360), (80, 480))
    assert all(shortest_delta(a.phase, b.phase) > 0 for a,b in zip(t.keys,t.keys[1:]))
    assert t.phase_at(10) == 2796202  # ties-even between packed 0 and 5592405
    assert t.phase_at(60) == 0


@pytest.mark.parametrize("doc,start,end,error", [
    ({}, 0, 4, "keys array"),
    ({"keys": []}, 0, 4, "anchor"),
    ({"keys": [{"tick": 0, "degrees": 0, "interpolation": "step"}]}, 0, 4, "exactly tick and degrees"),
    ({"keys": [{"tick": 1, "degrees": 0}, {"tick": 4, "degrees": 1}]}, 0, 4, "anchor"),
    ({"keys": [{"tick": 0, "degrees": 0}, {"tick": 5, "degrees": 1}]}, 0, 4, "anchor"),
    ({"keys": [{"tick": 0, "degrees": 0}, {"tick": 0, "degrees": 1}, {"tick": 4, "degrees": 1}]},
     0, 4, "strictly increasing"),
    ({"keys": [{"tick": True, "degrees": 0}, {"tick": 4, "degrees": 1}]}, 0, 4, "integer presentation"),
])
def test_track_shape_anchors_and_ticks_reject(doc, start, end, error):
    with pytest.raises(CameraBankError, match=error):
        BankTrack.from_authored(doc, start, end)


def test_local_presentation_and_direct_seek_use_exact_keys_across_wrap():
    t = track((1390, 359), (1400, 360), (1410, 361))
    # The enclosing runtime has selected 1400/1401 for global 3200/3201;
    # neither global time nor a frozen action counter is an input to sampling.
    expected = [q24(359), 16753915, 0, 23302, q24(1)]  # rounded deltas between packed keys
    ticks = [1390, 1395, 1400, 1405, 1410]
    assert [t.phase_at(tick) for tick in ticks] == expected
    assert [t.phase_at(tick) for tick in reversed(ticks)] == list(reversed(expected))
    assert t.phase_at(0) == expected[0]
    assert t.phase_at(3201) == expected[-1]


def test_half_steps_are_ties_even_and_terminal_endpoint_bypasses_long_float_division():
    for delta, first, second in [(1, 0, 1), (-1, 0, PHASE_MASK), (3, 2, 3), (-3, PHASE_TURN-2, PHASE_TURN-3)]:
        keys = (BankKey(0, 0), BankKey(2, delta & PHASE_MASK))
        t = BankTrack(0, 2, keys)
        assert t.phase_at(1) == first
        assert t.phase_at(2) == second
    t = BankTrack(0, MAX_CAMERA_TICK, (BankKey(0, 123), BankKey(MAX_CAMERA_TICK, HALF_TURN)))
    assert t.phase_at(MAX_CAMERA_TICK) == HALF_TURN
    assert segment_step_bounds(*t.keys, 0, 0) == (0, 0)
    assert segment_step_bounds(*t.keys, MAX_CAMERA_TICK, MAX_CAMERA_TICK) == (HALF_TURN-123,)*2
    with pytest.raises(CameraBankError, match="selected key segment"):
        segment_step_bounds(*t.keys, 10, 9)


def test_integer_unwrapped_step_bounds_contain_nominal_for_both_wraps_and_long_spans():
    rng = random.Random(132)
    for _ in range(500):
        start = rng.randrange(1 << 19)
        stop = rng.randrange(start + 2, MAX_CAMERA_TICK + 1)
        p0 = rng.randrange(PHASE_TURN)
        delta = rng.randrange(-HALF_TURN + 1, HALF_TURN)
        keys = (BankKey(start, p0), BankKey(stop, (p0+delta) & PHASE_MASK))
        t = BankTrack(start, stop, keys)
        a,b = sorted((rng.randrange(start,stop),rng.randrange(start,stop+1)))
        lo,hi = segment_step_bounds(*keys,a,b)
        assert min(delta,0) <= lo <= hi <= max(delta,0)
        for k in (a, (a+b)//2, b):
            step = shortest_delta(p0,t.phase_at(k))
            assert lo <= step <= hi


def test_polynomial_pair_handles_axes_wrap_and_both_octant_fold_sides():
    assert phase_sin_cos(0) == (0., 1.)
    assert phase_sin_cos(QUARTER_TURN) == (1., 0.)
    assert phase_sin_cos(HALF_TURN) == (0., -1.)
    assert phase_sin_cos(3 * QUARTER_TURN) == (-1., 0.)
    assert phase_sin_cos(PHASE_MASK)[0] < 0 < phase_sin_cos(1)[0]
    cases = range(0, PHASE_TURN, 1009)
    for p in (*cases, 1, PHASE_MASK, *(QUARTER_TURN//2+i for i in (-1,0,1))):
        s,c = phase_sin_cos(p)
        radians = tau * p / PHASE_TURN
        assert abs(s-sin(radians)) < 2**-21
        assert abs(c-cos(radians)) < 2**-21
    with pytest.raises(CameraBankError, match="canonical unsigned Q24"):
        phase_sin_cos(PHASE_TURN)


def test_exact_projection_boundary_and_reference_extent_normalization():
    # T=.5 and aspect=2 give K=1.5 exactly; compare at the actual reserve with no sqrt/libm fudge.
    t, a = (Fraction(1,2),)*2, (2,2)
    e = (0,0,Fraction(1,20250))
    at_threshold = ORIENTATION_BUDGET_1080P**2
    assert certify_orientation((1920,1080),t,a,e) == at_threshold
    assert certify_orientation((3840,2160),t,a,e) == at_threshold
    with pytest.raises(CameraBankError, match="exceeds the final"):
        certify_orientation((1920,1080),t,a,(0,0,e[-1]+Fraction(1,10**40)))


def test_projection_has_positive_depth_and_uses_outward_lens_and_final_axes():
    e = (Fraction(1,10**7),Fraction(1,10**5),Fraction(2,10**5))
    stock = orientation_error_sq_1080p((1920,1080),(.5,.5),(1.6,1.6),e)
    widened = orientation_error_sq_1080p((1920,1080),(.49,.51),(1.59,1.61),e)
    assert widened >= stock > 0
    assert orientation_error_sq_1080p((1920,1080),(.5,.5),(1.6,1.6),(0,0,0)) == 0
    with pytest.raises(CameraBankError, match="no positive lower forward depth"):
        certify_orientation((1920,1080),(.5,.5),(1.6,1.6),(1,0,0))
    with pytest.raises(CameraBankError, match="exceeds the final"):
        certify_orientation((1920,1080),(.5,.5),(1.6,1.6),(0.,.002,.005))
    with pytest.raises(CameraBankError, match="positive ordered lens bounds"):
        orientation_error_sq_1080p((1920,1080),(0.,.5),(1.6,1.6),e)
    with pytest.raises(CameraBankError, match="finite numeric bounds"):
        orientation_error_sq_1080p((1920,1080),(.5,.5),(1.6,1.6),(float("nan"),0,0))
