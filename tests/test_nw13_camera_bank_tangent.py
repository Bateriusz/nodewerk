"""Isolated D1 tangent arithmetic and its bounded projection interfaces."""

from dataclasses import replace
from fractions import Fraction
from math import radians, sqrt, tan
from pathlib import Path
import re
import shutil
import struct
import subprocess

import pytest

import film_camera_bank as bank
import film_camera_bank_driver as driver
import film_camera_bank_tangent as tangent
from film_wire_numeric import fp32, valid_lens
from offline_shader_pack import validate_dxil_container
from test_nw13_camera_bank_driver import _actual_scene, _bank, _graph


SHADER_DIR = Path(__file__).resolve().parents[1] / "shaders" / "nw13"
ASPECT = (Fraction(16, 9),) * 2


def _f32_from_word(word):
    return struct.unpack("<f",struct.pack("<I",word))[0]


def test_authoritative_packed_fold_with_rounded_above_pi_over_four_and_neighbors():
    encoded = (90.-2**-17,90.,90.+2**-17)
    nominal = (0.9999997615814209,0.9999999403953552,1.000000238418579)
    for value,reference in zip(encoded,nominal,strict=True):
        cert = tangent.certify_bank_tangent(value,ASPECT)
        assert tangent.nominal_bank_tangent(value) == reference
        low,high = cert.tangent_range
        assert low <= reference <= high
        # Independently calculated projection scale using the same fixed FOV.
        ideal = tan(radians(value)*.5)
        assert low < ideal < high
        assert 1102*max(ideal/low-1,1-ideal/high) < .001
    edge = tangent.certify_bank_tangent(90.,ASPECT)
    actual_angle = _f32_from_word(0x3f490fdb)
    assert actual_angle > tangent.proof._TAU.high/8
    assert edge.folded_radians[0] < actual_angle < edge.folded_radians[1]


@pytest.mark.parametrize("fov",[16.031,47.,53.125,55.762863256052974,120.234,170.])
def test_canonical_lens_bound_is_small_against_same_packed_mathematical_fov(fov):
    packed = fp32(fov)
    bound = tangent.certify_bank_tangent(packed,ASPECT)
    low,high = bound.tangent_range
    assert low < tangent.nominal_bank_tangent(packed) < high
    ideal = tan(radians(packed)*.5)
    assert low < ideal < high
    assert 1102*max(ideal/low-1,1-ideal/high) < .001
    if fov != packed:
        with pytest.raises(bank.CameraBankError,match="selected packed"):
            tangent.certify_bank_tangent(fov,ASPECT)


@pytest.mark.parametrize("fov",[0.,-90.,180.,float("nan"),True])
def test_tangent_inactive_on_invalid_packed_input(fov):
    with pytest.raises(bank.CameraBankError):
        tangent.certify_bank_tangent(fov,ASPECT)


def test_tiny_normal_tangent_does_not_certify_the_actual_q_products():
    fov = _f32_from_word(0x03e52ee1)
    assert valid_lens(fov,fp32(16/9),fp32(.1),16.)
    nominal = tangent.nominal_bank_tangent(fov)
    assert nominal == _f32_from_word(0x00800000)
    assert 0 < nominal*.5 < tangent.proof._NORMAL
    closest_lower_uv = _f32_from_word(0x3effffff)
    assert abs(fp32(fp32(2*closest_lower_uv)-1)) == tangent._UV_NONZERO
    with pytest.raises(bank.CameraBankError,match="not provably normal"):
        tangent.certify_bank_tangent(fov,ASPECT)
    # This second control's quotient is demonstrably positive normal, but the
    # actual subsequent coefficient at a nonzero near-center q can flush.
    normal = 2.**-116
    assert valid_lens(normal,fp32(16/9),fp32(.1),16.)
    assert tangent.nominal_bank_tangent(normal)>tangent.proof._NORMAL
    with pytest.raises(bank.CameraBankError,match="projected ray coefficient"):
        tangent.certify_bank_tangent(normal,ASPECT)
    # Prove the horizontal post-aspect multiply independently too.
    with pytest.raises(bank.CameraBankError,match="projected ray coefficient"):
        tangent.certify_bank_tangent(47.,(2.**-115,)*2)
    # This still very narrow lens clears the coefficient's representation
    # floor; it can independently fail the final reprojected-axis proof.
    wider = 2.**-94
    assert tangent.certify_bank_tangent(wider,ASPECT).tangent_range[0] > tangent.proof._NORMAL


def test_driver_proves_reference_window_with_candidate_and_rejects_extreme_finite_lenses():
    graph,root = _graph()
    scene,_,extent = _actual_scene(graph,root)
    track = _bank(0,12000,body=((7431,361.),))
    base = scene.shots[0]
    aspect = driver._stock_aspect(base.fov_degrees,base.aspect,base.near,base.far)
    lens = tangent.certify_bank_tangent(fp32(base.fov_degrees),aspect)
    summary = driver.certify_camera_windows(scene,{0:track},extent,
                    tangent_ranges={0:lens.tangent_range},visit_budget=50)
    assert summary.window_count == 5
    assert sqrt(summary.worst_orientation_error_sq_1080p)<.004

    for fov in (90.-2**-17,90.,90.+2**-17,170.):
        lens = tangent.certify_bank_tangent(fov,aspect)
        changed = replace(scene,shots=(replace(base,fov_degrees=fov),))
        result = driver.certify_camera_windows(changed,{0:track},extent,
                    tangent_ranges={0:lens.tangent_range},visit_budget=50)
        assert result.window_count == 5

    for fov in (fp32(179.99),180.-2**-16):
        lens = tangent.certify_bank_tangent(fov,aspect)
        assert lens.tangent_range[0]>10000
        extreme = replace(scene,shots=(replace(base,fov_degrees=fov),))
        with pytest.raises(bank.CameraBankError,match=r"shot 0 tick 0:.*(orientation error reserve|lower forward depth)"):
            driver.certify_camera_windows(extreme,{0:track},extent,
                       tangent_ranges={0:lens.tangent_range},visit_budget=50,first_tick=0,last_tick=0)


def test_actual_d1_sm60_has_bounded_ratio_not_opaque_tan_when_dxc_available(tmp_path):
    shader = (SHADER_DIR/"film_camera_bank.hlsl").read_text(encoding="utf-8")
    assert f"asfloat(0x{tangent._FOV_SCALE_BITS:08x}u)" in shader
    assert tangent._FOV_SCALE == driver._TAN_CONVERTER
    dxc = shutil.which("dxc")
    if not dxc:
        return
    src = tmp_path/"ratio.hlsl"
    src.write_text(
        '#include "film_camera_bank.hlsl"\n'
        'Buffer<float> inFov:register(t0);RWBuffer<float> outT:register(u0);\n'
        '[numthreads(1,1,1)]void LensProbe(){outT[0]=bankPackedFovTangent(inFov[0]);}\n',
        encoding="utf-8",
    )
    out,asm = tmp_path/"ratio.dxil",tmp_path/"ratio.ll"
    cmd = [dxc,"-WX","-HV","2021","-T","cs_6_0","-E","LensProbe","-I",str(SHADER_DIR),
           "-Fo",str(out),"-Fc",str(asm),str(src)]
    run = subprocess.run(cmd,capture_output=True,text=True,timeout=30)
    assert run.returncode == 0,run.stdout+run.stderr
    validate_dxil_container(out.read_bytes())
    ir = asm.read_text(encoding="utf-8")
    assert re.search(r"= fdiv float",ir), "expected a precise binary32 ratio"
    assert re.search(r"= fsub float 1\.800000e\+02,",ir)
    assert not re.search(r"dx\.op\.unary\.f32\(i32 (?:12|13|14),",ir)
    assert "dx.op.tertiary.f32" not in ir
