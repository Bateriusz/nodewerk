"""Isolated Common bank math; no scheduled/NFS1/native playback claim."""

from math import cos, dist, sin, sqrt, tau
from pathlib import Path
import re
import shutil
import struct
import subprocess

import pytest

import film_camera_bank as bank
from offline_shader_pack import validate_dxil_container


ROOT = Path(__file__).resolve().parents[1]
SHADER_DIR = ROOT / "shaders" / "nw13"
PHASES = (
    bank.PHASE_MASK - 1, bank.PHASE_MASK, 0, 1, 2,
    *(bank.QUARTER_TURN // 2 + i for i in (-1, 0, 1)),
    bank.QUARTER_TURN, bank.HALF_TURN, 3 * bank.QUARTER_TURN,
)


@pytest.mark.parametrize("authored_z", [-1., 1.])
def test_one_prepared_route_near_zero_wrap_and_octant_edges(authored_z):
    # The two structural-zero positive controls from design R2. The authored
    # axis is very far from the final prepared axis, even at phase zero.
    eye, target, authored = (7., -2., -3.), (7., -2., 1.), (0., 2.**-10, authored_z)
    assert bank.prepared_bank_up(eye, target, authored, 0) == (0., 1., 0.)
    assert bank.prepared_bank_up(eye, target, authored, 0) != authored
    for phase in PHASES:
        forward, right, up = bank.nominal_consumed_bank_axes(eye, target, authored, phase)
        assert forward == (0., 0., 1.)
        angle = tau * phase / bank.PHASE_TURN
        right_error = dist(right, (-cos(angle), -sin(angle), 0.))
        up_error = dist(up, (-sin(angle), cos(angle), 0.))
        # Compare actual nominal reconstructed axes to an independent circular
        # model, then use the exact same projection budget vocabulary as R2.
        bound = bank.certify_orientation((1920, 1080), (.5, .5), (1.7, 1.8),
                                         (0, right_error, up_error))
        assert sqrt(bound) < .001


def test_unsigned_wrap_and_seek_preserve_the_fixed_axis_and_signed_motion():
    start = bank.MAX_CAMERA_TICK - 8
    for direction in (-1, 1):
        keys = (bank.BankKey(start, (-2*direction) & bank.PHASE_MASK),
                bank.BankKey(start+8, (2*direction) & bank.PHASE_MASK))
        track = bank.BankTrack(start, start+8, keys)
        # 0.5 steps at ticks 1,3,5,7 deliberately exercise ties-even.
        phase_steps = (-2, -2, -1, 0, 0, 0, 1, 2, 2)
        for offset in (4, 8, 0, 1, 7, 5, 6, 2, 3):
            phase = track.phase_at(start + offset)
            assert phase == (phase_steps[offset]*direction) & bank.PHASE_MASK
            f, r, u = bank.nominal_consumed_bank_axes((0,0,0), (0,0,1), (0,1,1), phase)
            assert f == (0,0,1) and r[0] < 0 and u[1] > 0
            if phase:
                assert -u[0]*direction*phase_steps[offset] > 0
            else:
                assert u[0] == 0


def test_finite_old_stock_input_is_not_a_continuity_certificate(monkeypatch):
    # Astra's exact old stock accepted input, evaluated here with the new
    # uniform prepare branch. This is an allowed-arithmetic sensitivity probe,
    # not a native driver observation or an implementation of admission.
    eye = (0., 0., -.5)
    target = (.98376203, 1.77463818, 1.42761207)
    authored = (1.11269403, 2.00722075, 2.18024302)
    captured = []
    for eye_rsqrt_sign in (-1, 1):
        calls = 0

        def perturbed(value):
            nonlocal calls
            calls += 1
            # Perturb just the FIRST basis's forward reciprocal square root.
            # All later operations, including the consumer, are nominal.
            return bank.fp32((1 + (eye_rsqrt_sign * 2.1e-7 if calls == 1 else 0)) / sqrt(value))

        monkeypatch.setattr(bank, "_reciprocal_sqrt", perturbed)
        captured.append(bank.nominal_consumed_bank_axes(eye, target, authored, 0))
        assert calls == 6  # Three prepare normalization steps and three from the stored result.
    separation = dist(captured[0][1], captured[1][1])
    assert separation > .10
    # No common nominal frame can lie less than separation/2 from both right
    # axes. The projection certificate must reject such a claimed envelope.
    with pytest.raises(bank.CameraBankError, match="final 1080p-equivalent"):
        bank.certify_orientation((1920, 1080), (.5, .5), (16/9, 16/9), (0, separation/2, 0))


def test_degenerate_basis_is_not_mislabeled_as_a_zero_bank_identity():
    with pytest.raises(bank.CameraBankError, match="cannot normalize"):
        bank.prepared_bank_up((0,0,0), (0,0,0), (0,1,0), 0)
    with pytest.raises(bank.CameraBankError, match="cannot normalize"):
        bank.prepared_bank_up((0,0,0), (0,0,1), (0,0,1), 0)


def test_paired_binary32_constants_and_actual_sm60_compile_when_available(tmp_path):
    shader = (SHADER_DIR / "film_camera_bank.hlsl").read_text(encoding="utf-8")
    for term in (bank._TAU_PER_PHASE, *bank._SIN_POLY, *bank._COS_POLY):
        bits = struct.unpack('<I', struct.pack('<f', term))[0]
        assert f"asfloat(0x{bits:08x}u)" in shader

    # Always test the exact CPU/HLSL constants above. As with other film
    # references, the portable gate can run without DXC. Compile a genuine
    # CS6.0 body where available; do not pretend DXIL constitutes GPU playback.
    dxc = shutil.which("dxc")
    if not dxc:
        return
    src = tmp_path / "bank_probe.hlsl"
    src.write_text(
        """#include "film_camera_bank.hlsl"
Buffer<uint> values : register(t0);
RWBuffer<uint> witnessResult : register(u0);
[numthreads(1,1,1)]
void BankProbe() {
    float3 eye = asfloat(uint3(values[0], values[1], values[2]));
    float3 target = asfloat(uint3(values[3], values[4], values[5]));
    float3 referenceUp = asfloat(uint3(values[6], values[7], values[8]));
    uint phase = bankSegmentPhase(values[9], values[10], values[11], values[12], values[13]);
    float3 storedUp = bankPreparedUp(eye, target, referenceUp, phase);
    witnessResult[0] = asuint(storedUp.x);
    witnessResult[1] = asuint(storedUp.y);
    witnessResult[2] = asuint(storedUp.z);
    witnessResult[3] = phase;
}
""",
        encoding="utf-8",
    )
    assembly = tmp_path / "bank_probe.ll"
    blob = tmp_path / "bank_probe.dxil"
    ran = subprocess.run(
        [dxc, "-WX", "-HV", "2021", "-T", "cs_6_0", "-E", "BankProbe",
         "-I", str(SHADER_DIR), "-Fo", str(blob), "-Fc", str(assembly), str(src)],
        capture_output=True, text=True, timeout=30,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
    validate_dxil_container(blob.read_bytes())
    ir = assembly.read_text(encoding="utf-8")
    assert re.search(r'dx\.op\.unary\.f32\(i32 26,', ir)  # Round_ne, not truncation/away.
    assert ir.count("Rsqrt(") == 3   # Conditioning stages, including at a dynamic zero phase.
    assert "dx.op.tertiary.f32" not in ir  # No contracted multiply-add in the precise helper.
