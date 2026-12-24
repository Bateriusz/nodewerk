"""R3 outward optical-frame controls, not graph/native admission or playback."""
from fractions import Fraction
from math import cos, dist, sin, sqrt, tau
import random
from types import SimpleNamespace

import pytest

import film_camera_bank as bank
import film_camera_bank_proof as proof
from film_wire_numeric import fp32
from nw13_scene import CameraShot, camera_state


EXTENT = (1920, 1080)
TANGENT = (Fraction(49, 100), Fraction(51, 100))
ASPECT = (Fraction(16, 9),) * 2


def fixed(vector):
    return tuple(map(proof.CameraLane.fixed, vector))


def certify(forward, up, phase, extent=EXTENT):
    return proof.certify_bank_frame(extent, TANGENT, ASPECT, forward, up, phase)


def independent_frame(eye, target, ref_up, nominal_phase):
    def unit(v):
        length = sqrt(sum(x*x for x in v))
        return tuple(x/length for x in v)

    def cross(a, b):
        return tuple(a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1)))

    f = unit(tuple(b-a for a,b in zip(eye,target,strict=True)))
    r = unit(cross(f,ref_up))
    u = unit(cross(r,f))
    angle = float(nominal_phase)*tau/bank.PHASE_TURN
    banked_up = tuple(cos(angle)*a+sin(angle)*b for a,b in zip(u,r,strict=True))
    return f, cross(f,banked_up), banked_up


@pytest.mark.parametrize("with_z", [-1, 1])
def test_structural_near_parallel_neighbor_keeps_both_paths_within_actual_raster(with_z):
    eye, target, up = (7,-2,-3), (7,-2,1), (0,2**-10,with_z)
    forward = proof.effective_forward(fixed(eye), fixed(target))
    assert forward[:2] == fixed((0,0))
    point_zero = certify(forward, fixed(up), proof.PhaseBand.fixed(0))
    assert sqrt(point_zero.orientation_error_sq_1080p) < .003
    cut_band = proof.PhaseBand(-1, 1)
    fhd = certify(forward, fixed(up), cut_band)
    uhd = certify(forward, fixed(up), cut_band, (3840,2160))
    wide = certify(forward, fixed(up), cut_band, (2880,1080))
    assert fhd.orientation_error_sq_1080p == uhd.orientation_error_sq_1080p
    assert point_zero.orientation_error_sq_1080p < fhd.orientation_error_sq_1080p
    assert fhd.orientation_error_sq_1080p < wide.orientation_error_sq_1080p < Fraction(2,25)**2
    for nominal in (-1, 0, 1):
        packed = nominal & bank.PHASE_MASK
        actual = bank.nominal_consumed_bank_axes(eye, target, up, packed)
        ideal = independent_frame(eye, target, up, nominal)
        assert all(dist(a,b) <= bnd for a,b,bnd in zip(actual,ideal,fhd.axis_errors,strict=True))


@pytest.mark.parametrize("eye,target,up,stage", [
    ((0,0,-.5), (.98376203,1.77463818,1.42761207), (1.11269403,2.00722075,2.18024302),
     "prepared right"),
    ((0,0,0), (1,2,3), (1,2+2**-16,3+2**-15), "consumed right"),
])
def test_review_controls_distinguish_prepared_and_consumed_denominators(eye,target,up,stage):
    eye,target,up = (tuple(map(fp32,v)) for v in (eye,target,up))
    # Both reported operands actually yield finite nominal values. R2
    # requires rejecting what cannot be certified, not just numerical zero.
    assert bank.nominal_consumed_bank_axes(eye,target,up,0)
    forward = proof.effective_forward(fixed(eye),fixed(target))
    with pytest.raises(bank.CameraBankError, match=stage + " normalization"):
        certify(forward,fixed(up),proof.PhaseBand(-1, 1))


def test_normalization_can_resolve_all_angles_without_falsely_losing_nominal_unit_length():
    forward, up = fixed((0,0,1)),fixed((0,1,1))
    # At opposite quadrants each component separately crosses zero, but
    # ideal F cross rotated up has norm 1 for every matched pose.
    phase = proof.PhaseBand(-bank.PHASE_TURN, bank.PHASE_TURN, 1)
    result = certify(forward,up,phase)
    assert sqrt(result.orientation_error_sq_1080p) < .03
    for p in (1, bank.PHASE_MASK, bank.QUARTER_TURN, bank.HALF_TURN, 3*bank.QUARTER_TURN):
        actual = bank.nominal_consumed_bank_axes((0,0,0),(0,0,1),(0,1,1),p)
        ideal = independent_frame((0,0,0),(0,0,1),(0,1,1),p)
        assert all(dist(a,b)<=bnd for a,b,bnd in zip(actual,ideal,result.axis_errors,strict=True))


@pytest.mark.parametrize("sign", [-1, 1])
def test_unwrapped_phase_error_compares_the_same_tick_even_at_wrap_and_long_end(sign):
    a = bank.BankKey(12, (bank.PHASE_TURN - 600000) if sign > 0 else 600000)
    b = bank.BankKey(bank.MAX_CAMERA_TICK, (a.phase + sign*6_800_000) & bank.PHASE_MASK)
    delta = bank.shortest_delta(a.phase,b.phase)
    t = bank.BankTrack(a.tick,b.tick,(a,b))
    ticks = [a.tick, a.tick+1, 1111, 40_000_000, 1_003_000_000, b.tick-1, b.tick]
    for first,last in zip(ticks,ticks[1:],strict=False):
        band = proof.PhaseBand.segment(a,b,first,last)
        for k in (first, (first+last)//2, last):
            offset = Fraction(delta*(k-a.tick), b.tick-a.tick)
            nominal = a.phase + offset
            actual = a.phase + bank.shortest_delta(a.phase,t.phase_at(k))
            assert band.low <= nominal <= band.high
            assert abs(actual-nominal) <= band.error_quanta
            if a.tick < k < b.tick:
                # Model legal worst relative interpolation directions with
                # exact rational operations, independent of Python's replay.
                gain = (1 + bank._ALPHA_ROUNDOFF)*(1 + proof._U) - 1
                for direction in (-1,1):
                    steps = min(abs(delta), round(abs(offset)*(1+direction*gain)))
                    assert abs(a.phase + sign*steps - nominal) <= band.error_quanta
    for endpoint in (a,b):
        band = proof.PhaseBand.segment(a,b,endpoint.tick,endpoint.tick)
        assert band.low == band.high and band.error_quanta == 0
        assert int(band.low) & bank.PHASE_MASK == endpoint.phase


def test_rejects_uncertain_or_unusable_forward_and_raster_without_new_angle_floor():
    with pytest.raises(bank.CameraBankError, match="forward normalization"):
        certify((proof.CameraLane(-1,1), *fixed((0,0))),fixed((0,1,0)),proof.PhaseBand.fixed(0))
    with pytest.raises(bank.CameraBankError, match="forward normalization"):
        certify(fixed((0,0,2**-69)),fixed((0,1,0)),proof.PhaseBand.fixed(0))
    with pytest.raises(bank.CameraBankError, match="finite binary32"):
        certify(fixed((0,0,1)),fixed((0,2**128,0)),proof.PhaseBand.fixed(0))
    with pytest.raises(bank.CameraBankError, match="prepared right normalization"):
        certify(fixed((0,0,1)),fixed((0,2**100,0)),proof.PhaseBand.fixed(0))
    with pytest.raises(bank.CameraBankError, match="positive raster"):
        certify(fixed((0,0,1)),fixed((0,1,0)),proof.PhaseBand.fixed(0),(0,1080))
    with pytest.raises(bank.CameraBankError, match="orientation error reserve"):
        certify(fixed((0,0,1)),fixed((0,1,0)),proof.PhaseBand.fixed(0),(240000,1080))
    # The physical threshold is a valid dot, not the magnitude of bank or
    # an arbitrary world-unit floor. A tiny but representable cross can pass.
    assert certify(fixed((0,0,1)),fixed((0,2**-40,1)),proof.PhaseBand.fixed(0))


@pytest.mark.parametrize("transition", ["linear", "smoothstep"])
def test_selected_incoming_up_and_varying_effective_poses_fit_one_continuous_certificate(transition):
    # Use the actual stock camera resolver. These trusted constant controls
    # make the effective axis affine in monotonic alpha (after easing);
    # endpoints are therefore an analytic box, not sampled estimates.
    def shot(name,start,end,target,up,transition="cut",span=0):
        return CameraShot(id=name,start_tick=start,end_tick=end,position=(0.,0.,0.),
                          target=target,up=up,fov_degrees=53.125,near=.1,far=50.,
                          aspect=16./9.,transition=transition,transition_ticks=span,
                          position_track=None,target_track=None)

    incoming = (0.,1.,.125)
    prev = shot("preceding",0,200,(.125,-.125,1.),(0.,-1.,0.))
    next_shot = shot("certified",200,380,(.25,.25,1.125),incoming,transition,80)
    scene = SimpleNamespace(shots=(prev,next_shot),contiguous_shots=True,cuts=set(),film_surfaces=None, film_camera_optics=None)
    keys = (bank.BankKey(200,bank.q24(359.75)),bank.BankKey(380,bank.q24(361.)))
    track = bank.BankTrack(200,380,keys)
    phase = proof.PhaseBand.segment(*keys,200,279)
    # Cover the stock float lerp by an outward error allowance from its
    # normal-scale operands and eased alpha (2^-20 is > their operation sum).
    forward = tuple(proof.CameraLane(min(a,b),max(a,b),2**-20)
                    for a,b in zip(prev.target,next_shot.target,strict=True))
    result = certify(forward,fixed(incoming),phase)
    assert sqrt(result.orientation_error_sq_1080p) < .06
    for tick in range(200,280):
        effective = camera_state(scene,tick,action_tick=123)
        assert effective.shot_id == next_shot.id and effective.up == incoming
        nominal = keys[0].phase + Fraction(bank.shortest_delta(keys[0].phase,keys[1].phase)*(tick-200),180)
        ideal = independent_frame(effective.position,effective.target,effective.up,nominal)
        actual = bank.nominal_consumed_bank_axes(effective.position,effective.target,effective.up,
                                                 track.phase_at(tick))
        assert all(dist(a,b)<=bnd for a,b,bnd in zip(actual,ideal,result.axis_errors,strict=True))
    assert camera_state(scene,199).up != incoming


def test_certificate_contains_independent_allowed_rsqrt_directions_and_contract_alternatives(monkeypatch):
    rng = random.Random(132)
    for _ in range(40):
        eye = (4.,-1.,-2.)
        target = (fp32(4+rng.uniform(-.25,.25)),
                  fp32(-1+rng.uniform(-.25,.25)), fp32(-1+rng.uniform(-.25,.25)))
        up = (.125,1.,.25)
        p = rng.randrange(bank.PHASE_TURN)
        forward = proof.effective_forward(fixed(eye),fixed(target))
        bound = certify(forward,fixed(up),proof.PhaseBand.fixed(p))
        analytic = independent_frame(eye,target,up,p)

        def alternate_rsq(x):
            return fp32((1 + rng.choice((-1,1)) * 0.85*float(proof._RSQ_REL)) / sqrt(x))

        def alternate_cross(a,b):
            return tuple(fp32(a[j]*b[k]-fp32(a[k]*b[j])) if rng.choice((False,True))
                         else fp32(fp32(a[j]*b[k])-a[k]*b[j])
                         for j,k in ((1,2),(2,0),(0,1)))

        with monkeypatch.context() as model:
            model.setattr(bank,"_reciprocal_sqrt",alternate_rsq)
            model.setattr(bank,"_cross_f32",alternate_cross)
            for _ in range(6):
                actual = bank.nominal_consumed_bank_axes(eye,target,up,p)
                assert all(dist(a,b)<=e for a,b,e in zip(actual,analytic,bound.axis_errors,strict=True))
